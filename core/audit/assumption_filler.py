"""The local-model filler for the assumption templates (core/audit/assumptions.py).

The model reads one claim and its paragraph and proposes which templates the claim rests on,
with each value written exactly as the document writes it: names ("PETROV"), phones ("Item 1"),
numbers and handles ("+1 (212) 555-0122", "@northstar"), apps, quoted words, a count and a time
range in the document's own words. It never writes an id, a time zone or a UTC time.

Code then turns those words into typed AssumptionParams, and drops anything it cannot tie to
the document or the case data. It fails closed at every step:

- Every value must appear verbatim in the claim or its paragraph. Anything else is dropped.
  A message's quoted words (sender, record_time, meaning) must lie inside quotation marks in
  the claim: "call" in "placed a Telegram call" is the claim's own word, not a message anyone
  wrote. A quoted name the proposal also gives as a party ('the Teams user "ThisIs
  DfirTwo"') is not a message either.
- A sender is never a party the claim writes only as the one written to ("wrote to the
  Discord user X", "SUBJECT-1's iMessage to (919) 888-7386", "told REYES"): the sender check
  would test the wrong person, and a failed check contradicts the claim.
- Names resolve to persons the expert created (exact name or surname, one match only).
  Phones resolve to devices by id, label or a name the expert gave the device ("TARGET PHONE",
  one match only). Numbers and user ids resolve to accounts by app
  and identifier, the way the checks match accounts. A handle stays a handle where the
  template takes one, and the checks resolve it from the data; a template that takes no
  handles drops the proposal. A handle the model wrote as an account ("@northstar") is kept as
  a handle the same way. Zero or several matches for any other value drop it too.
  When the words are not an account's identifier, three more lookups are tried, each with
  one answer only. A number written another way ("(919) 888-7386" for "+19198887386",
  `phone_digits`) finds its account. A person the expert created, written as an account
  ("SUBJECT-1" on Signal), is that person, whose accounts the checks take from confirmed
  stipulations and links; if an account not confirmed as theirs carries the same name, the
  proposal is refused. A phone written as an account ("the TARGET PHONE's Kik account") is
  that phone's own accounts on the app, as the phone recorded them, never its owner's links.
  The display name of exactly one account finds that account. A number or a display name
  finds an account only on a phone app or on an app the claim names, so the words alone
  never pick the app. Accounts are never merged.
- A channel must be named in the claim ("Telegram", or "texted" for SMS, "call" for calls).
  A model never narrows a search to a channel the document did not name. An export's own
  name for an app ("Wickr Pro", "Kik Messenger", "Native Messages") is named by the word a
  document uses for it ("Wickr", "Kik", "iMessage"; `APP_ALIASES`) only when no other app in
  the case goes by that word. A capitalized word counts only as written or in capitals
  ("Teams", never "the teams met"). No count or absence is read from an app that holds more
  than the word names (iOS "Native Messages" holds iMessage and SMS together).
- A call the model proposed without its parties gets them from the claim's words
  (`_call_parties`): each person the expert created whom the claim names, and each number,
  identifier or quoted display name it writes, on the one app the claim names for the call
  ("a Signal call"; `_call_app`). Each must be exactly one person or one account, and plainly
  a party: not someone's ("PETROV's phone"), not after "of", "for", "about" or "posing as",
  and not in a claim with a second clause ("after speaking with"). Both sides must be read,
  or one account and the phone; an unknown handle, address or number refuses. Else nothing is
  filled.
  The channels become "call" and that app, so the time check searches that app's
  calls only. A call on no named app (a native phone call) or on two is left as it was.
- A call's stated length ("about two minutes", "a minute and a half", "more than two
  minutes") is turned into seconds by code, with any bound the claim writes right before it
  (`duration_range`). "Just over" and "nearly" stay near the number, and only an
  examiner can judge them.
- A count's number must appear in the claim, in figures or words ("thirteen"), and its
  comparison ("at least", "at most", exactly) is read from the claim's words by code, not
  taken from the model. The count check
  counts messages between two parties in both directions, so a count of calls or "times",
  or of messages one side sent or received ("sent 10 messages to"), is refused.
- A time range must match the dates and times the document states (see `check_window`).
  The zone is the phone's zone from the case data; UTC only if the document says UTC. A
  zone the document writes beside the time ("11:11 a.m. EDT") is read by code, never taken
  from the model, and the phone's zone must have its offset then, or the range is refused.
  Code reads the claim's own plain dates and times (`stated_windows`: "On March 12, 2026",
  "between March 20 and March 23, 2026", "At about 7:58 p.m. on March 9, 2026", "On April
  30, 2023, at approximately 11:11 a.m. EDT") and builds those ranges itself, the way the
  signed case01 sheet writes them. A time of day it cannot read is never widened to the
  whole day. When the model's range
  is refused or missing, the range the claim states on the same day (or its only one) is used
  instead, and still goes through `check_window`. A quoted message the claim dates gets its
  time assumption from code when the model gave none: the sender's parties and words with the
  claim's one stated range. The model's arithmetic is never needed for a plain stated date.
- A sender assumption the model left without a party gets the person the claim names as the
  writer of the quoted words ("PETROV wrote", "PETROV texted REYES"), read by code
  (`stated_sender`) from the verb nearest before the quote ("asked on TikTok:", "told REYES
  by iMessage:", "sent a Signal message to (919) 888-7386 reading", "wrote to the Discord user
  'X':"), when that name matches exactly one person the expert created. Otherwise it stays
  without a party and is refused as before. A claim that quotes a message and names its
  writer that way, with no sender assumption at all, gets one from code: the claim's one
  quoted message (`the_quote`) sent by that person, on the one app the claim names.
- A claim whose type needs a meaning assumption and got none gets it from code on the claim's
  one quoted message: the words a kept sender or time assumption already quotes, or else the
  one quote in the claim that is no name and follows a verb of saying or a colon. Two quotes,
  or any doubt, add nothing. Meaning has no check, so only the expert's acceptance covers it.
- Every proposed assumption is core. The model does not get to mark one optional.
- A claim must not be judged on its easy parts (`coverage_gap`): each claim type needs its
  key template (a meaning claim needs "meaning", a count needs "message_count", ...), a stated
  date needs a time range, a stated time of day a range that states it, and a quoted message
  in a claim of any type a sender assumption. Otherwise the claim gets no assumptions at
  all and stays unproven. It judges only proposals whose parameters fit their template: a
  sender naming two parties, which the builder drops, does not count as testing who sent it.

Proposals then go through TemplateAssumptionBuilder, which validates them again.
"""

from __future__ import annotations

import functools
import json
import re
import sqlite3
import unicodedata
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError

from core import encryption
from core.audit import (
    about_a_day,
    call_tally,
    case_events,
    document_zone,
    loose_time,
    named_writer,
    no_contact,
    own_date,
    own_length,
    plain_sentence,
    range_words,
    saved_contact,
    told_or_typed,
    touching_words,
    whole_claim,
    year_words,
)
from core.audit._llm_json import (
    PROMPTS_DIR,
    BadModelOutput,
    CallRecorder,
    JsonModel,
    fill_prompt,
    load_prompt,
    model_run_id,
    prompt_version,
    required_placeholders,
    run_json_call,
)
from core.audit._local_model import LocalModel, open_job_run
from core.audit.assumptions import (
    CODE_ONLY_TEMPLATES,
    PARTY_FIELDS,
    TEMPLATES,
    Proposal,
    Template,
    from_proposal,
    local_window,
    parse_params,
)
from core.audit.checks import run_checks
from core.audit.checks._common import (
    CALL_CHANNEL,
    NOT_COPY,
    SERVICE_CHANNELS,
    Account,
    CaseData,
    Key,
    _ts,
    also_named,
    calls_for_accounts,
    first_few,
    fmt_key,
    key,
    name_only,
    namespace,
    parties,
    person_party,
    resolve_handle,
)
from core.audit.checks.claim_date import written_date, wrong_weekday
from core.contracts import AssumptionKind, CheckOutcome, Claim, ClaimType, ModelRun, TimeWindow
from core.identity.aliases import answers as alias_answers
from core.identity.aliases import (
    either_lowered,
    either_spans,
    in_lower_case,
    person_names,
    without_the,
)
from core.identity.aliases import key as alias_key
from core.identity.aliases import spans as alias_spans
from core.review import account_names
from core.review.device_names import keys as phone_keys
from core.review.device_names import logged_names, name_key
from core.usable_time import usable_sql
from core.zones import ZONE_CHANGED, device_zones, recorded_spans, resolve_zone, zone_info

PROMPT_FILE = "assumptions.md"
PLACEHOLDERS = frozenset({"claim", "paragraph", "templates", "channels"})
MAX_PROPOSALS = 8
# The filler's own version, recorded in each assumptions run (open_run's code_version). Bump it
# when a change alters which proposals are kept or what code adds, so two runs of the same
# model and prompt that test different claims can be told apart.
#   2: #160's guards, and code adds a meaning assumption and a stated writer's sender.
#   3: #164, #169, #172 (sent_by, each_way), #186 (person aliases) and #190 (positions found in
#      the claim as written) change which proposals are kept and what code adds.
#   4: #201 reads a whole day tied to an event the expert entered (case_events).
#   5: a name the expert gave a number reads as that number, in a model's answer and in the
#      claim's own words; person and phone names match with or without "the"; a call's time
#      range drops words a claim that quotes nothing never quoted; a range whose words state
#      one plain range takes code's reading of them; "texting" names SMS and "spoke by phone"
#      a call.
#   6: a whole-day date written with a part of the day ("in the early hours of", "on the
#      evening of", "late on") is not read, instead of being widened to the whole day; a
#      number the model writes on the call channel ("call") as its app is read in the call log
#      on ruling R1's terms.
#   7: the fills found on the hosted-model practice runs of 2026-11-10: a phone named as a
#      party of a no-contact claim is its exact owner's accounts; code adds who placed a call
#      (template `caller`) for the plain call forms; a text message's number on no app is read
#      on the phone's one messaging app, and bare digits match a WhatsApp id; a message cue
#      takes "wrote to X on <app>"; approximate ranges, whole months and timed open ranges
#      are read by code, and a claim dated only by a month or a year needs a window;
#      "exchanged messages" proposed as an event is read as an each-way count, and a phone
#      can be a side of a count.
#   8: a comma the claim writes inside a closing quotation mark is the claim's, not the
#      message's, and is dropped from the quoted words.
#   9: a communication, timing or count claim needs every person it names (outside quoted
#      words and a time range's words) bound to a core assumption, the one a quoted message
#      went to included, and a day dated from another ("two days before ...") needs a time
#      range; code adds the one recipient the claim writes to a message's time row.
#  10: a call's clause may end with the app it was on ("called X on Telegram"); a claim that
#      times one act from another ("six minutes later", "within a minute of") gives no act a
#      range from its stated time; a claim about what a message refers to does not date the
#      message by the time it states (found on a development phone, 2026-11-16).
#  11: a call's other side may be described by its app ("called the Instagram user ...") and
#      given with its id beside its name (', user ID ...'), when both are one account; a
#      comma inside a quoted name's closing mark is the claim's.
#  12: words no check reads add a core event only an expert carries (#265).
#  13: on a communication, timing or count claim, a person_identity naming no account or
#      handle, only a phone's exact owner by confirmed stipulation, is refused; "connected"
#      beside a tested call length is read (never "connected X with Y"); a call "that was
#      answered (or connected) and lasted ...", one "placed ... from <PHONE> to ..." by that
#      phone's exact owner, and one with an unlabelled id beside the other side's name get
#      their caller row; a person written right before their number ("SUBJECT-2's number,
#      ...", "SUBJECT-2 at ...") comes off the call's time range when a core identity row ties
#      them, with a core event row holding the rest (coverage recount, 2026-11-21).
#  14: a call's clause may hold an ordinal after its article ("placed a second Signal call
#      to"), whose word still keeps the core event, and may name the other side by what the
#      log shows ("from the party displayed as "X""); both get their caller row (v5 pre-run
#      replay on development phones, 2026-11-25).
#  15: more ways to name the other side as a saved contact or a phone number, which no check
#      reads, keep the core event ('the phone number "X"', '"X" (a number)', "contact Marc
#      Garage", '"X", who is his contact', '"X" on WhatsApp, his contact'), as filler 14's
#      'the contact "X"' and 'the number "X"' do (Claude review on #279, 2026-11-25).
#  16: a clock time beside two acts joined in order (", after which X wrote", "followed by",
#      "and then", "subsequently") is the first act's, so no range is read from it unless
#      its own words hold the joining word; a quoted message an answer answered ('answered
#      X's question "..."') does not get the answer's clock time, and "answered" is another
#      act on a quoted message, as "replied" is (v5 fidelity audit, V150 and V068,
#      2026-12-05). As merged (#283), one position rule decides which row keeps the time:
#      a second act starts at a joining word, a "when" clause, a reply word after another
#      act, or a second finite act verb; only a row whose quote and times come before it
#      keeps the time, and the act after "after which" got an open range to 6 a.m.
#  17: the act after the first gets no range at all ("after which" writes no end, so any end
#      could fail a true claim), and in a claim of two acts a row with no quote keeps no time
#      (code cannot tell which act it times). More second acts read: a "who" clause on a
#      person, a that/which clause with its own subject ('told PETROV that SMITH wrote',
#      'that had been sent', 'that was later forwarded'), "phoned", "dialed", "reached (out to)"
#      a person, and a leading "Following (REYES's) call at ...". Punctuation inside the marks
#      is not part of the quote (Claude review round 8 on #283 and rounds 9 to 19 on #285).
#  18: a count or an absence whose one kind of contact is calls, written as the noun ("no
#      call history with X", "four calls with X"), reads a number the model put on the call
#      channel as the call log's; an absence of that kind is filled on the call channel
#      alone, so it reads every app's calls with the number and no message. A verb, a side
#      or a kind of call ("never called", "calls from", "missed calls") is still refused
#      (v5 accuracy diagnosis, 2026-12-08).
#  19: the paragraph a claim is read with is the whole paragraph across a page break, not the
#      stored row it names (its first page part): one part alone could hold another date's
#      year ("On March 3, 2025, ..." then, past the break, "On May 7, 2026, ..."), and the
#      claim's "May 7" was read in 2025 (Grok round 1 on #300).
#  20: a claim that writes only "iMessage" or only "SMS" for a phone's own messages reads, on
#      an app that holds both (iOS "Native Messages"), the service the case stores per message
#      (contracts and schema 0.10.0) instead of the whole app: no expert-only event for the
#      word, and a count or an absence on that service alone. "Texted", "a text message" or a
#      service the case does not store keep the old reading.
#  21: a communication, timing or count claim with a core time row, checks on every core row
#      and no core identity row for a person it names whom only an account ties to its rows
#      (a confirmed identity link or owner) gets a core person_identity row for that person,
#      which no check reads: rule 3d'' (rules 0.7.0) reads person_ids alone and took such a
#      claim as naming no person, so an open "complicates" on its time did not block. The
#      claim keeps its checks (a failed one still contradicts) and a SUPPORTED needs the
#      expert (Claude review on #288; Arsh 2026-12-09: "Merge as signed, fix gap later").
#  22: every quoted span of every claim is read whole against the quotes its tested rows
#      read, and fails closed: once the rows' words are blanked, anything left but
#      whitespace, the claim's own sentence punctuation or a lone dash or apostrophe is a
#      quoted phrase no row reads, an expert-only event. A sender row and a time row reading
#      "same. bring them thurs" made 'DIAZ texted ORLOV "same. bring them thurs with the
#      cash"' code-SUPPORTED: a check finds a row's words inside a longer message (Claude duet
#      on #312, on main).
#  23: beside a row that tests a call and no row that reads its direction (`caller`), the
#      words that say which way the call went ("to", "from", "placed", "made", "called",
#      "outgoing", "answered", "ORLOV's call", "a call by X") are a part no check reads, so the
#      claim keeps a core event (claim extraction X6, case03 R009: a call placed the other way
#      passed a timing claim's time row). Beside such a row only `_CALL_FREE_WORDS`, a closed
#      list of words that never say who placed the call, may stand (Grok review on 0c6cfa4).
#      Every quoted span of every claim the fill step reads is read once, over the spans the
#      claim's text pairs and those `_unquoted` pairs after leads are blanked (a quote glued to
#      "reading" is read), every span beside call rows; "?" and "!" inside a quote beside the
#      rows' words hold the claim (Claude duet on 5db49b6).
#  24: a weekday, a time zone or (beside a call row) an app word the claim writes outside the
#      kept window, which no row reads, keeps a core event: "..., a Friday", "... Pacific
#      time", "a messaging app call" (validation overseer real-path probe on #312 162406d). A
#      weekday right before its date, and a zone `written_zone` reads, still stand. (23 is
#      #312; a later lander renumbers.)
#  25: an "after" or "before" clause with its own subject and past verb ('after SUBJECT-2
#      requested a ride', '17 minutes after SUBJECT-2 left the group') is a second act, so a
#      row with no quote keeps no clock time; a quote in the main clause around one such
#      clause set off by commas keeps it, and the colon of "9:05" and the dots of "a.m." no
#      longer end a quote's clause (fidelity validation, v5 V025, Android 13 D063, 2026-12-15).
#  26: a claim that its one call was answered ("answered a call from X", "the call was
#      answered"), stating no length, gives the call's time row a length of at least one
#      second (`ANSWERED_S`), which the time check reads (policy P1, Arsh, 2026-12-09).
#      "answered" alone counts as read only beside a caller row, since it also says who took
#      the call (Claude review 2 on #304).
#  27: a claim that writes a date with the wrong weekday ("Tuesday, April 24, 2023", a Monday)
#      gets a core `claim_date` row naming those words, which the calendar check reads (rule 1c,
#      rules 0.9.0, Arsh, 2026-12-24). A range on that date is still refused.
#  28: a word near a stated call length has a far end on its own side (`duration_range`).
#      "Just over a minute" was 61 seconds to a day, so a call of 30 minutes passed, and "just
#      under ten minutes" passed a call of one second. "Nearly" and "almost" are below the
#      number, no longer 25% either side of it, and each such word, "well over" and the like
#      included, keeps a core event for the examiner (validation overseer, 2026-12-24).
#  29: a count of calls by who placed them or by kind ("three calls with X: two outgoing and
#      one incoming", "two FaceTime video calls with X"), or an absence of calls one side
#      placed ("logged no calls from X"), is read when the whole sentence is one of a closed
#      list of plain forms (`call_tally.py`), as called_by and call_kinds of contracts 0.10.0.
#  30: a claim that places its act after another and gives its own clock time ("about six
#      minutes later, at 9:14 p.m., X called Y") keeps that time when the words are one of a
#      closed list right before it (`_LATER`); how long after what stays an expert's part.
#  31: who placed a call the claim puts on no app is read when its other side is a person the
#      expert named or a display name that is one account ("the TARGET PHONE received a call
#      from SUBJECT-4"); the row reads every app's calls (`_caller_on_no_app`).
#  32: "no contact of any kind" between a phone or its one owner and one other party is read
#      when the whole sentence is one of a closed list of plain forms (`no_contact.py`), also
#      over a whole month or year. A core event stands beside the absence, so a record between
#      the two contradicts the claim and finding none waits for an examiner.
#  33: a number or an e-mail address a phone's contact list saves under a quoted name, held by
#      no account in the case, is read when the whole sentence is one of a closed list of
#      plain forms (`saved_contact.py`): one contact row for each. Identity claims only, so no
#      check supports one alone.
#  34: a display name on one Skype id written with and without Skype's own "8:" before it is
#      one account (`checks/_common.norm_identifier`), so a caller row is made for it.
#  35: two days are one range only where the claim writes one ("between March 17 and March 24"),
#      and a date, a month or a call length is read only when the words beside it are on a short
#      list (`touching_words.py`): never "every day but", "the week of", "a maximum of".
#  36: "on or about March 13" (also "around", "approximately", and at an end of a range) is set
#      aside before the claim is read and put back in the words of each time range on that date:
#      the checks pass on the date as written and stay open on every other day
#      (`about_a_day.py`). An absence and "a message about March 13" are not read so.
#  37: a date is read as the act's only when it is the claim's own (`own_date.py`: never "after the
#      date of June 2", "on the phone seized on June 2"), and a length only when it is the call's
#      (`own_length.py`: never "which rang for two minutes"). A zone's name after a comma or "in"
#      is read ("June 2, 2026, Pacific time"). "Just over ten seconds" reaches 20 seconds. "On and
#      before June 2" takes in June 2.
#  38: a date is read only when the claim tells one act: never "DIAZ called on June 2 and REYES
#      wrote", "On June 2, DIAZ reported that REYES wrote", "DIAZ was in Miami", and a heading's or
#      a cite's date is no act's. "During June 2" and "in the period from June 2 to June 9,
#      inclusive" are read. A length is read only in a few whole shapes.
#  39: a zone after a time written without dots or a space ("9:22pm, UTC+3", "1:22pm CT") is read
#      or refused as after "9:22 p.m.": it was passed over, and the time read in the phone's zone.
#      A date and a call's length are read only when the claim, from its first word to its last, is
#      one of the plain sentences `plain_sentence.py` writes out, and a length only when everybody
#      the claim names is one of the call's two parties. This replaces the lists of words that
#      kept a date or a length unread (37, 38): "with pictures he took on June 2", "spoke to him
#      for two minutes with ORLOV" were on none of them. Every name in such a claim must be one the
#      case knows ("the FBI received the message on June 2", `_check_names`).
#  40: "On June 2, REYES told DIAZ, (quote)" names no message and no app: when the typed words fail
#      it and the log holds a call that day that may be theirs, it stays unproven
#      (`told_or_typed.py`). "Told Said", "told DAY": a listed word is a name where a person stands.
#      "DIAZ sent REYES a message", "asked REYES": the name after any act the grammar lists is the
#      one it was done to, so a sender row naming REYES is refused (`_done_to`), as after "told".
#  41: a model's sender row is kept only when the claim's own words say, in a form code reads,
#      that its party wrote the quoted words, and that nobody else did (`named_writer.py`): not
#      REYES in "REYES, DIAZ asked, (quote)", and neither of "DIAZ and REYES wrote (quote)". The
#      sender code adds from the claim (`stated_sender`) must pass the same reading.
#  42: "no contact before May 1, 2023" runs from the phone's first record with a usable date
#      (`core/usable_time.py`), as the absence check reads the phone's span.
#  43: a region's word alone is a zone ("9:07 p.m. Eastern", "[UTC]"), and a claim with no zone
#      beside its time is read in the one its document states for all its times
#      (`document_zone.py`), never in the phone's. A zone code does not read, one the claim
#      names away from its time that is not the phone's, or a document's own words for its zone
#      that code does not read, is refused: the claim is not tested (finds I4 and I5).
#      An end the words do not give ("before March 12", "after 9 p.m.") is never the model's
#      guess (W17); the claim's own loose words stay beside a range the model copied short
#      (`loose_time.marked`); "and 1 a.m." is no day (W29); "March 3 and 4" is one range (W30).
#  44: the number in a phone's, a person's or a number's name ("Item 1", "TARGET PHONE 2") is no
#      count (`_count_words`). "No more than", "no fewer than", "up to", "a maximum of" and "or
#      less" are read as "at most" or "at least", and a count that is a range, an estimate, a
#      part of more or denied ("three or four", "or so", "13 more", "did not have five") is
#      refused, where it was read as that exact number. "Texted" or "a text message" on an app
#      called "SMS" reads every phone message service stored there (`_texts_by_any_service`).
#      An account an export shows by name only is found by that name when it is the only one.
#  45: every word of the claim must be read by a check (`_left_over`, `whole_claim.py`,
#      `range_words.py`; finds R1, R2, R3, R5, W1, W2, W6, W10 to W15, W22, W25). A word that turns
#      the claim's truth and that no row holds leaves the claim not tested, and the reason names
#      it; another gets the claim an event only an expert carries. A check that fails beside an
#      unread word never contradicts the claim. A row is tried on each other range its words may
#      mean ("since March 12" with that day or without it, a day with no year in the year before
#      or after), and the claim is not tested when the outcome changes, or when the document states
#      another year than the one read for a day with none. A phone the claim says a
#      message was sent from must be the writer's. "Spoke by phone" asks for a call that was
#      answered and is no voicemail (`NOT_ANSWERED`). "Half an hour" and "two hours" are read to
#      the minute, and a call up to a quarter longer is the expert's (`_a_little_longer`). A
#      message the claim calls a reply is the expert's where code finds nothing before it from the
#      other side (`_replies`). A year is read only where the text writes one (`_stated_years`), and
#      a year such as 9999 is not read at all (`unread_year`).
#  46: a display name the case also gives another account, by a saved contact or in other
#      letters, is that of two accounts (`_accounts_named`), and gets no caller row where the
#      other is on a call (`_caller_on_no_app`).
FILLER_VERSION = "46"
MAX_WINDOW_DAYS = 400
TIME_SLACK = timedelta(minutes=15)
_DAY = timedelta(days=1)

# What each template means, for the prompt. Every template in TEMPLATES must have one.
TEMPLATE_HELP: dict[str, str] = {
    "sender": "the quoted message was sent by one party. Needs quoted_text; one party.",
    "record_time": (
        "the quoted message (or a call between the parties) happened in a time range. "
        "Needs window, and quoted_text or channel 'call' with parties. For a call, a stated "
        "length goes in duration."
    ),
    "message_count": (
        "one phone holds a number of messages between two parties in a time range. "
        "Needs count, window, exactly one phone and two parties."
    ),
    "no_contact": "two parties had no contact in a time range. Needs window and two parties.",
    "same_account": "two or more handles are one account on one app. Needs handles and one app.",
    "contact_entry": (
        "a phone has a saved contact (quoted_text = the saved name) with a number. "
        "Needs one phone, quoted_text and the number as an account."
    ),
    "weekday_date": (
        "a weekday named in the quoted message ('monday') means the date the claim gives. "
        "Needs quoted_text and the window of that date."
    ),
    "meaning": "the quoted words mean what the claim says they mean. Needs quoted_text.",
    "authorship": "a person personally wrote what an account sent. Needs people and accounts.",
    "person_identity": "an account or handle belongs to a person. Needs people.",
    "role": "a person played the role the claim states (directed, chose, led). Needs people.",
    "event": "an event the claim states happened (a seizure, a meeting, a delivery).",
    # code-only (CODE_ONLY_TEMPLATES): never in a prompt
    "caller": "who placed one call, read by code from the claim's plain words.",
    "claim_date": "the weekday the claim writes is its date's, by the calendar alone.",
}

# A party written right after a verb of telling ("PETROV instructed REYES by Telegram"): the
# one written to, whom only a two-sided assumption tests (_writes_a_recipient).
_TOLD_RE = re.compile(
    r"\b(?:instructed|asked|ordered|directed|warned|reminded|urged|informed|told|answered|"
    r"replied\s+to|wrote\s+to|sent\s+to)\s+(?:the\s+)?$",
    re.IGNORECASE,
)

# The templates whose check asks every record to involve each side (involves_all): only these
# test whom a message went to; a sender row tests its writer alone.
_TWO_SIDED = frozenset({"record_time", "message_count"})


def _sides(p: Proposal) -> int:
    """How many sides a proposal names: each person, and its accounts and handles as one more
    (core/audit/checks/_common.parties)."""
    params = p.params if isinstance(p.params, Mapping) else p.params.model_dump()
    return len(params.get("person_ids") or []) + bool(
        params.get("account_ids") or params.get("handles")
    )


# The claim types rules 0.5.0 may make SUPPORTED (checked) on checks alone: every person such a
# claim names must be bound to the records its assumptions test (unbound_person).
_CHECKED_TYPES = frozenset({ClaimType.COMMUNICATION, ClaimType.TIMING, ClaimType.COUNT})

# The template a claim of each type must keep, or the claim gets no assumptions.
REQUIRED_TEMPLATES: dict[ClaimType, frozenset[str]] = {
    ClaimType.CONTENT_MEANING: frozenset({"meaning"}),
    ClaimType.ROLE: frozenset({"role"}),
    ClaimType.COUNT: frozenset({"message_count"}),
    ClaimType.ABSENCE: frozenset({"no_contact"}),
    ClaimType.TIMING: frozenset({"record_time", "no_contact"}),
    ClaimType.COMMUNICATION: frozenset({"sender", "record_time", "message_count"}),
    ClaimType.IDENTITY: frozenset(
        {"same_account", "contact_entry", "person_identity", "authorship"}
    ),
    ClaimType.EVENT: frozenset({"event", "role"}),
}

# Words in a claim that name a channel. App names count as themselves.
CHANNEL_WORDS: dict[str, tuple[str, ...]] = {
    "sms": ("sms", "text message", "texted", "texts", "texting", "text"),
    "call": (
        "call",
        "called",
        "calls",
        "phoned",
        # speaking by phone is a call ("VARGA and ODUM spoke by phone for eight minutes")
        "spoke by phone",
        "spoken by phone",
        "talked by phone",
        "spoke on the phone",
        "talked on the phone",
    ),
}
# "PETROV spoke with REYES by phone", "had a phone conversation": a call whose words stand apart
_SPOKE_BY_PHONE_RE = re.compile(
    r"\b(?:spoke|spoken|talked|conversed)\s+(?:with|to|and)\s[^.;:,]{1,60}?\s"
    r"((?:by|over|on)\s+(?:the\s+)?(?:tele|cell\s?|mobile\s)?phone)\b"
    r"|\b(?:tele|cell\s?|mobile\s)?phone\s+conversations?\b",
    re.IGNORECASE,
)
# Words for a phone's own messages, whether or not the case holds an app by that name.
_PHONE_MESSAGE_WORDS = (*CHANNEL_WORDS["sms"], "imessage", "imessages", "mms", "rcs")
# Words a document uses for an app that real exports name another way (a UFDR says "Wickr
# Pro", "Kik Messenger", "Native Messages"). Such a word names the export's app only when no
# other app in the case goes by it too. A word with a capital letter counts only as written
# here or in capitals ("Teams" or "TEAMS", never "the teams met"); a lowercase one in any case.
APP_ALIASES: dict[str, tuple[str, ...]] = {
    "wickr pro": ("Wickr",),
    "wickr me": ("Wickr",),
    "kik messenger": ("Kik",),
    "microsoft teams": ("Teams",),
    "native messages": ("iMessage", "iMessages", "MMS", *CHANNEL_WORDS["sms"]),
}
# Apps that hold more than the word that names them, with what they hold: iOS "Native Messages"
# holds iMessage and SMS together. The report and the claim page say so on a claim that names
# or rests on one (core/report/html.py, mixed_app_note).
WIDER_APPS: dict[str, str] = {"native messages": "iMessages and SMS"}
# Checks whose answer depends on every record on the app they search. On a wider app a count
# would count, and an absence would fail on, messages the claim does not name.
WHOLE_APP_TEMPLATES = frozenset({"message_count", "no_contact"})
# The app an import gives a record with no source app: on a phone, its own call log. A call
# claim that names no app and writes the other party as a phone number is searched there
# (validation ruling R1).
NATIVE_CALL_APP = "unknown"
# The call channel's own words, which a model may write as an account's app.
_CALL_CHANNEL_WORDS = frozenset({"call", "calls"})
# Words that make a claim about a phone's own text message ("sent ... a text message", "texted"),
# for reading a number written on no app. "text" alone is left out: "the text of the message".
_TEXT_MESSAGE_RE = re.compile(r"\b(?:sms|mms|text[\s-]?messages?|texted|texting)\b", re.I)
# "a text that read" is a message too (`_texts_by_any_service`).
_A_TEXT_RE = re.compile(
    r"\b(?:a|the|this|that|following)\s+text\s+(?:that|which|reading|saying|stating)\b", re.I
)
# The words a model may write as an account's app for a phone's text messages.
_TEXT_CHANNEL_WORDS = frozenset({NATIVE_CALL_APP, *CHANNEL_WORDS["sms"], "text messages"})
# The rows that pick messages on an app, which `_bind_named_app` binds to the claim's app.
_APP_ROW_TEMPLATES = frozenset({"sender", "record_time", "message_count", "no_contact"})
_IMESSAGE_RE = re.compile(r"\bi-?messages?\b", re.IGNORECASE)
_BY_PHONE_RE = re.compile(r"\b(?:by|over|via)\s+(?:the\s+)?(?:tele)?phone\b", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\be-?mail(?:s|ed|ing)?\b", re.IGNORECASE)
# Apps whose names are also plain words ("a second line", "a weak signal"). Written without a
# capital, the word may name no app, so code reads no count or absence on it. A search for one
# message may still include it, since searching one more app finds no message the words lack.
# "Accounts" and "Recents" are names exports give a phone's own stores ("his accounts"). The
# message and calling apps read only with a capital elsewhere (_OTHER_CALL_APPS_CAP_RE,
# _OTHER_MESSAGE_APPS_CAP_RE) are here too, so a case's own Outlook is no app in "the
# outlook for Friday" (CodeRabbit on #265).
_PLAIN_WORD_APPS = frozenset(
    {"line", "signal", "session", "wire", "element", "accounts", "recents", "teams", "meet",
     "duo", "messenger", "slack", "outlook", "yahoo", "hinge", "bumble", "imo", "briar",
     "twitch", "steam"}
)  # fmt: skip
# Templates whose check reads exactly two sides.
TWO_SIDED_TEMPLATES = frozenset({"message_count", "no_contact"})
# The templates whose time range a check tests.
_TIMED = frozenset({"record_time", "message_count", "no_contact", "weekday_date"})
# Templates whose quoted_text is the words of a message (a contact entry's is a saved name, a
# weekday's the claim's own words).
MESSAGE_TEXT_TEMPLATES = frozenset({"sender", "record_time", "meaning"})


class FillerDrop(BaseModel):
    """One thing the filler refused, for the run log and the CLI."""

    model_config = ConfigDict(frozen=True)

    claim_id: str
    index: int | None  # position in the model's list; None for the whole claim
    reason: str
    model_call_id: str | None
    records: tuple[str, ...] = ()  # the calls and messages code named in it, never the model's


# ---------------------------------------------------------------- model output


class _Window(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_written: StrictStr = Field(min_length=1, max_length=300)
    start: StrictStr  # local wall clock, 'YYYY-MM-DDTHH:MM'
    end: StrictStr  # local wall clock, exclusive
    zone: Literal["phone", "UTC"]


class _Count(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: int = Field(ge=0)


class _Account(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_written: StrictStr = Field(min_length=1, max_length=200)
    app: StrictStr = Field(min_length=1, max_length=60)


class _Duration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_written: StrictStr = Field(min_length=1, max_length=100)


class _ProposalOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: StrictStr
    people: list[StrictStr] = Field(default_factory=list, max_length=4)
    accounts: list[_Account] = Field(default_factory=list, max_length=4)
    handles: list[StrictStr] = Field(default_factory=list, max_length=4)
    phones: list[StrictStr] = Field(default_factory=list, max_length=2)
    channels: list[StrictStr] = Field(default_factory=list, max_length=4)
    quoted_text: StrictStr = Field(default="", max_length=500)
    count: _Count | None = None
    duration: _Duration | None = None
    window: _Window | None = None


class _FillOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assumptions: list[dict[str, Any]] = Field(max_length=MAX_PROPOSALS)


def fill_schema(template_ids: Iterable[str], channels: Iterable[str]) -> dict[str, object]:
    s = {"type": "string"}
    strs = {"type": "array", "items": s, "maxItems": 4}
    return {
        "type": "object",
        "properties": {
            "assumptions": {
                "type": "array",
                "maxItems": MAX_PROPOSALS,
                "items": {
                    "type": "object",
                    "properties": {
                        "template_id": {"type": "string", "enum": sorted(template_ids)},
                        "people": strs,
                        "accounts": {
                            "type": "array",
                            "maxItems": 4,
                            "items": {
                                "type": "object",
                                "properties": {
                                    "as_written": s,
                                    "app": {"type": "string", "enum": sorted(channels)},
                                },
                                "required": ["as_written", "app"],
                                "additionalProperties": False,
                            },
                        },
                        "handles": strs,
                        "phones": {"type": "array", "items": s, "maxItems": 2},
                        "channels": {
                            "type": "array",
                            "items": {"type": "string", "enum": sorted(channels)},
                            "maxItems": 4,
                        },
                        "quoted_text": s,
                        "count": {
                            "anyOf": [
                                {"type": "null"},
                                {
                                    "type": "object",
                                    "properties": {"value": {"type": "integer", "minimum": 0}},
                                    "required": ["value"],
                                    "additionalProperties": False,
                                },
                            ]
                        },
                        "duration": {
                            "anyOf": [
                                {"type": "null"},
                                {
                                    "type": "object",
                                    "properties": {"as_written": s},
                                    "required": ["as_written"],
                                    "additionalProperties": False,
                                },
                            ]
                        },
                        "window": {
                            "anyOf": [
                                {"type": "null"},
                                {
                                    "type": "object",
                                    "properties": {
                                        "as_written": s,
                                        "start": s,
                                        "end": s,
                                        "zone": {"type": "string", "enum": ["phone", "UTC"]},
                                    },
                                    "required": ["as_written", "start", "end", "zone"],
                                    "additionalProperties": False,
                                },
                            ]
                        },
                    },
                    "required": [
                        "template_id",
                        "people",
                        "accounts",
                        "handles",
                        "phones",
                        "channels",
                        "quoted_text",
                        "count",
                        "duration",
                        "window",
                    ],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["assumptions"],
        "additionalProperties": False,
    }


# ---------------------------------------------------------------- text helpers


class Reject(ValueError):
    """One proposal (or one value in it) cannot be used."""


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def _verbatim(value: str, *texts: str) -> bool:
    v = _nfc(value.strip())
    return bool(v) and any(v in _nfc(t) for t in texts)


def _words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", text.lower()) + " "


def _as_written(text: str, word: str) -> str:
    """The text's own spelling of a word or phrase code read in lower case (`_words`,
    casefold), for a refusal reason that quotes it; the word as given when the text does not
    write it. A reason never shows the claim's words in a case the claim did not write
    (fidelity validation, 2026-12-15: "'november'")."""
    parts = re.findall(r"[^\W_]+", word)
    if not parts:
        return word
    rx = re.compile(
        r"(?<![^\W_])" + r"\W+".join(map(re.escape, parts)) + r"(?![^\W_])", re.IGNORECASE
    )
    # the claim's own words before a quoted message's: "NOVEMBER rain" in a quote is not
    # the "november" code read outside it (Claude review on #303)
    m = rx.search(_unquoted(text)) or rx.search(text)
    return m.group(0) if m else word


def _has_word(text: str, phrase: str) -> bool:
    return f" {phrase} " in _words(text)


def _name_spans(text: str, name: str) -> list[tuple[int, int]]:
    """Where the text names this person the expert created: the whole name in any case
    ("SUBJECT-1", "Daniel Petrov"), or a last name of several as written or in capitals
    ("PETROV")."""
    words = _words(name).split()
    if not words:
        return []
    found = [r"(?<![a-z0-9])" + r"[^a-z0-9]+".join(map(re.escape, words)) + r"(?![a-z0-9])"]
    parts = name.split()
    if len(parts) > 1:
        found += [
            rf"(?-i:(?<![\w-]){re.escape(x)}(?![\w-]))" for x in (parts[-1], parts[-1].upper())
        ]
    return [m.span() for f in found for m in re.finditer(f, text, re.IGNORECASE)]


@functools.lru_cache(maxsize=4096)
def _identifier_patterns(ident: str) -> tuple[re.Pattern[str], ...]:
    """How `_identifier_spans` finds one identifier: whole, as `_ident_spans` reads it ("lena"
    is not in "lena.2", "lena..2" or "lena:x"); after an id label, whose colon may touch it
    ("user ID:4984911", "id:lena"); and, at six characters or more, anywhere."""
    tail = rf"({re.escape(ident)})(?![\w@-]|[.:]+[\w@-])"
    out = [re.compile(rf"(?i:\b{_ID_LABEL})(?<![\w.@-]){tail}")]
    if len(ident) >= 6:
        out.append(re.compile(rf"(?<![\w.:@-]){tail}"))
    return tuple(out)


def _ident_spans(text: str, ident: str) -> list[tuple[int, int]]:
    """Where the text writes this identifier whole, in any case: not inside a longer one
    ("7001002" is not in "70010023" or "dp_garage" in "dp_garage2")."""
    pattern = rf"(?<![\w.:@-]){re.escape(ident.strip())}(?![\w@-]|[.:]+[\w@-])"
    return [m.span() for m in re.finditer(pattern, text, re.IGNORECASE)]


def _numbers_in(words: list[str]) -> int:
    """How many counts the words write: "twenty one" (from "twenty-one") is one, "one to two"
    is two (Codex on #172)."""
    n, i = 0, 0
    while i < len(words):
        if _count_word(words[i]):
            n += 1
            tens = _NUMBER_WORDS.get(words[i], 0)
            ones = _NUMBER_WORDS.get(words[i + 1], 0) if i + 1 < len(words) else 0
            if tens >= 20 and tens % 10 == 0 and 1 <= ones <= 9:
                i += 1
        i += 1
    return n


def _count_word(w: str) -> bool:
    """A word that may write a message count: a number word, or digits too short to be an
    account number ("70010023" left over is an account no side holds; Codex on #172)."""
    return _number(w) is not None and not (w.isdigit() and len(w) > 4)


# An address or identifier with an app's name in it: "x@gmail.com", "live:.cid.5638", "zoom.us".
_ADDRESS_RE = re.compile(r"\S+@\S+|\S*:\S+|\S+\.(?:com|net|org|us|io)\b\S*", re.IGNORECASE)
# A web address alone, for the readers that keep times ("9:31") but skip addresses: one with
# a scheme or "www." whatever its suffix ("https://PIXEL.dev/notes"), or a common suffix. An
# address ends at a space or an angle bracket, so "<https://x.dev/notes>,SMS" leaves the SMS
# phone's name outside it, and a host starts after any other mark, so "SMS,https://x.com"
# does too. A scheme-less address runs from its host through any path to the suffix, so
# "PIXEL.dev/docs/x.com" is one address and PIXEL in it is no phone, but that path stops at
# a colon, so "SMS/https://x.com" leaves SMS outside the scheme's address. A host with any
# suffix, and any port, followed by a path ("x.dev:8443/notes/SMS") is an address too
# (CodeRabbit on #265).
_WEB_ADDRESS_RE = re.compile(
    r"\b[a-z][a-z0-9+.-]*://[^\s<>]+|\bwww\.[^\s<>]+"
    r"|(?<![\w./-])[\w.-]+(?:/[^\s<>:]*?)?\.(?:com|net|org|us|io)\b[^\s<>]*"
    r"|(?<![\w./-])[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}(?::\d+)?/[^\s<>]*",
    re.IGNORECASE,
)


def _has_alias(text: str, alias: str) -> bool:
    """An APP_ALIASES word in the text: any case when it is lowercase, else as written or in
    capitals."""
    if alias.islower():
        return _has_word(text, alias)
    return any(
        re.search(rf"(?<![A-Za-z0-9]){re.escape(a)}(?![A-Za-z0-9])", text)
        for a in (alias, alias.upper())
    )


_MONTHS = {
    m: i + 1
    for i, names in enumerate(
        [
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ]
    )
    for m in names
}
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE_RE = re.compile(
    rf"\b({_MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!:)(?:,?\s+(\d{{4}}))?"
    rf"(?:\s*(?:to|through|thru|and|until|-|–)\s*(?:({_MONTH_RE})\.?\s+)?(\d{{1,2}})\b(?!:)"
    # "March 12, 2026 and 1 a.m. on March 13" gives an hour there, not March 1 (find W29)
    rf"(?!\s*[ap]\.?\s?m\b)(?:,?\s+(\d{{4}}))?)?",
    re.IGNORECASE,
)
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_WD_RE = "|".join(_WEEKDAYS)
_NUM_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_YEAR_RE = re.compile(r"\b(19\d\d|20\d\d)\b")
# Where four digits are a year: after a month or a day, or a word that leads to one. "2025 Elm
# Street", "at 2025 hours", "$2025" and "(646) 555-2025" are not.
_YEAR_LEAD_RE = re.compile(
    r"(?:^|\b(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?,?\s+(?:of\s+)?"
    r"|\d(?:st|nd|rd|th)?,?\s+|(?<!\d)\d{1,2}[/.-]\d{1,2}[/.-]"
    r"|\b(?:in|of|since|until|till|through|during|year|for|and|to|from|late|early|mid|before|after|by"
    r"|between|or|throughout|spring|summer|fall|autumn|winter)[\s-]+(?:the\s+year\s+)?"
    r"|[\u2013(,/-]\s*|\b(?:day|eve),?\s+)$",
    re.IGNORECASE,
)
_NO_YEAR_RE = re.compile(
    r"\s*(?:hours|hrs|dollars|messages|texts|calls|records)\b"
    r"|\s+(?:[NSEW]\.?\s+)?[A-Z][\w.]*\s+(?:[A-Z]\w*\s+)?(?:St|Street|Ave|Avenue|Rd|Road|Blvd|"
    r"Boulevard|Dr|Drive|Ln|Lane|Ct|Court|Way|Place|Pl|Highway|Hwy|Parkway)\b"
)
_DIGITS_LEAD_RE = re.compile(r"(?:(?<!\d)\d{3}[\s).-]+|[$\u00a3\u20ac]\s*)$")
_ANY_YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d\d)(?!\d)")
_ISO_REST_RE = re.compile(r"-\d\d-\d\d(?!\d)")
# "On May 30, 2025 District Court ...": a year after a month and a day is one, whatever follows
_DAY_LEAD_RE = re.compile(rf"\b(?:{_MONTH_RE})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+$", re.IGNORECASE)
_TIME_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)(?![a-z])", re.IGNORECASE)
# "9:31:04", "21:14:05Z", ISO "T21:14:05" (Claude review on #265: a word boundary missed the
# last two)
_SECONDS_RE = re.compile(r"(?<![\d:])\d{1,2}:[0-5]\d:[0-5]\d(?![\d:])")
# "lasted 0:12:45": a length, not a time of day
_LENGTH_BEFORE_RE = re.compile(
    r"(?i)\b(?:lasted|lasting|lasts|duration(?:\s+of)?|length(?:\s+of)?|for)\s+"
    r"(?:(?:about|approximately|roughly|nearly|almost|around)\s+)?$"
)


def _app_text(text: str) -> str:
    """The claim's words an app may be named in: no quoted message, handle or address."""
    return _HANDLE_RE.sub(" ", _ADDRESS_RE.sub(" ", _unquoted(text)))


# what stands before a quote that writes it as a party's name, not as a message: a bracket
# ('@northstar ("Daniel Petrov,")') or a role word ('to the Kik user "ThisIs DFIRTwo,"',
# 'displayed as "Josh Hickman,"'); never 'wrote to @northstar: "Petrov"'
_PARTY_BEFORE_QUOTE_RE = re.compile(
    r"(?i)(?:\(|\b(?:to|from|with|by|as|user|account|contact|handle|user\s*name|username|"
    r"name|named|called|alias|aka|known\s+as|display\s+name))\s*$"
)
# a quote at the start of the sentence or a clause is a party only as the clause's subject,
# with a verb of saying right after it (`_SUBJECT_AFTER_QUOTE_RE`: 'On November 6, 2022,
# "ThisIs DfirTwo" asked'); 'and then, "Petrov".' and 'and then, "Petrov" on Telegram.' are
# messages (CodeRabbit on #265)
_CLAUSE_START_RE = re.compile(r"(?:^|,)\s*$")


def _quote_is_a_party(flat: str, start: int, end: int) -> bool:
    """True when the claim writes the quote at flat[start:end] where a party's name stands."""
    before = flat[:start]
    if _PARTY_BEFORE_QUOTE_RE.search(before):
        return True
    return bool(_CLAUSE_START_RE.search(before) and _SUBJECT_AFTER_QUOTE_RE.match(flat, end))


def _states_seconds(text: str) -> bool:
    """True when the words state a time of day to the second ("at 9:31:04", "for 09:31:04
    UTC"), not a length ("lasted 0:12:45")."""
    return any(
        _ZONED_AFTER_RE.match(text, m.end()) or not _LENGTH_BEFORE_RE.search(text[: m.start()])
        for m in _SECONDS_RE.finditer(text)
    )


_TIME24_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b(?!\s*(?:a\.?m|p\.?m))", re.IGNORECASE)
# The words code reads as "about" a time: 8 minutes either side (ABOUT_MINUTES).
_ABOUT_W = r"(?:about|approximately|around)"
# "between 9 and 11 p.m.": the bare first hour takes the second time's a.m. or p.m. So does
# "between approximately 2:06 and 2:22 p.m." and "between 2:06 and about 2:22 p.m."
_BARE_HOUR_RE = re.compile(
    rf"\b(?:between|from)\s+(?:{_ABOUT_W}\s+)?(\d{{1,2}})(?::(\d{{2}}))?\s*"
    rf"(?:and|to|until|till|through|thru|-|–)\s*(?:{_ABOUT_W}\s+)?$",
    re.IGNORECASE,
)

OPEN_START = ("before", "prior to", "until", "up to")
OPEN_END = ("after", "since", "onward", "onwards", "later")

# Zones a document writes beside a time ("11:11 a.m. EDT"). An abbreviation is its fixed UTC
# offset. A generic name ("ET", "Eastern Time") is the zone whose offset on that day it means.
# The phone's zone must have that offset at the time (`LocalAssumptionFiller._read_zone`).
_H = timedelta(hours=1)
WRITTEN_ZONES: dict[str, timedelta | str] = {
    "utc": timedelta(0),
    "gmt": timedelta(0),
    "est": -5 * _H,
    "edt": -4 * _H,
    "cst": -6 * _H,
    "cdt": -5 * _H,
    "mst": -7 * _H,
    "mdt": -6 * _H,
    "pst": -8 * _H,
    "pdt": -7 * _H,
    "akst": -9 * _H,
    "akdt": -8 * _H,
    "hst": -10 * _H,
    "eastern standard time": -5 * _H,
    "eastern daylight time": -4 * _H,
    "central standard time": -6 * _H,
    "central daylight time": -5 * _H,
    "mountain standard time": -7 * _H,
    "mountain daylight time": -6 * _H,
    "pacific standard time": -8 * _H,
    "pacific daylight time": -7 * _H,
    "et": "America/New_York",
    "ct": "America/Chicago",
    "mt": "America/Denver",
    "pt": "America/Los_Angeles",
    "eastern time": "America/New_York",
    "central time": "America/Chicago",
    "mountain time": "America/Denver",
    "pacific time": "America/Los_Angeles",
    # the region's word alone ("9:07 p.m. Eastern", "9:07 p.m. Eastern Standard"; `_LONE_ZONE`)
    "eastern": "America/New_York",
    "central": "America/Chicago",
    "mountain": "America/Denver",
    "pacific": "America/Los_Angeles",
    "eastern standard": -5 * _H,
    "eastern daylight": -4 * _H,
    "central standard": -6 * _H,
    "central daylight": -5 * _H,
    "mountain standard": -7 * _H,
    "mountain daylight": -6 * _H,
    "pacific standard": -8 * _H,
    "pacific daylight": -7 * _H,
    **document_zone.CITY_TIMES,  # "Chicago time"
}
# Abbreviations only in capitals ("est" is not a zone); spelled-out names in any case.
_ZONE = (
    r"(?:(?-i:UTC|GMT|AKST|AKDT|[ECMP][SD]T|HST|[ECMP]T)"
    r"|(?:eastern|central|mountain|pacific)(?:\s+(?:standard|daylight))?\s+time)\b"
)
# The region's word alone, "9:07 p.m. Eastern": a zone where the sentence goes on as it would
# after a time (find I4 of 2026-12-30: it was read in the phone's zone). Where a name may go on
# ("9:07 p.m. Central Park", "9:07 p.m. Mountain View police") it is no zone code reads
# (`_UNREAD_LONE`). A name in capitals ("9:07 p.m. Eastern DIAZ wrote") starts a new word group.
_REGION = r"(?i:eastern|central|mountain|pacific)(?:\s+(?i:standard|daylight))?"
_LONE_ENDS = (
    r"(?=\s*(?:$|[,.;:)\]\-\u2013\u2014])|\s+(?:(?i:on|and|or|to|through|until|till|when|while|as|"
    r"from|by|with|that|which|in|at|for|he|she|they|it|the|a|an|his|her|their)\b"
    r"|(?-i:[A-Z][A-Z0-9'\u2019-]+)\b))"
)
_LONE_ZONE = rf"(?:{_REGION}\b{_LONE_ENDS})"
_CITY = document_zone.CITY_TIME
_ZONE_AT = rf"(?:{_ZONE}|{_CITY}|{_LONE_ZONE})"  # a zone right after a time
_CLOCK_END = r"(?:(?:\b|(?<=\d))[ap]\.?m\.?|\bnoon|\b\d{1,2}:\d{2})"
# "9 p.m. EDT", "9 p.m. (EDT)", "9:00 p.m., Pacific time", "9 p.m. in Pacific time". After a comma
# "CT" may be a person ("at 9:07 p.m., CT called"), so the two-letter ones count there only after
# "in" or in brackets.
_BEFORE_A_ZONE = r"(?:\s*(?:in\s+)?[(\[]?|\s*,\s*(?:in\s+[(\[]?|[(\[]|(?!(?-i:[ECMP]T)\b)))"
_TIMED_ZONE_RE = re.compile(rf"{_CLOCK_END}{_BEFORE_A_ZONE}(?P<z>{_ZONE_AT})", re.IGNORECASE)
# A zone that code does not read, so the range is never put in the phone's zone instead: an
# abbreviation not in capitals ("pdt", or "pt" all in lowercase, since "Pt." after a time may
# be a place), an offset ("UTC+3"), a zone outside the US and UTC
# ("BST", "CET", "bst"), or another zone's name ("Central European Time", "central european
# time"). A zone outside the US and UTC counts in capitals or all in lowercase, never in title
# case ("Sgt. Reyes"), and the lowercase ones that are English words ("west", "art") never
# count.
_OFFSET_ZONE = (
    r"(?:(?i:utc|gmt)\s*[+\-−]\s*\d"
    # or an offset with no name, "+0300", "-05:00" (Codex on #152). Never a range's other end:
    # "10:00-10:30 a.m." goes on to a.m. or p.m., and no offset passes 14 hours.
    r"|[+\-−](?:0\d|1[0-4]):?[0-5]\d(?![\d:])(?!\s*[ap]\.?\s?m\b))"
)
_OTHER_ABBRS = (
    "BST IST CET CEST EET EEST MSK GST PKT ICT WIB SGT HKT PHT JST KST AWST ACST ACDT AEST AEDT"
    " NZST NZDT AST ADT NST NDT BRT SAST SST"
).split()
_OTHER_ZONE = (
    rf"(?:{'|'.join(_OTHER_ABBRS)}|WET|WEST|ART|CAT|EAT|WAT|ChST"
    rf"|{'|'.join(a.lower() for a in _OTHER_ABBRS if a != 'SGT')}|chst)\b"
)
_ZONE_REGIONS = (
    r"european|british|greenwich|india|indian|china|japan|korea|singapore|hong\s+kong"
    r"|philippine|australian|new\s+zealand|atlantic|newfoundland|alaska|alaskan|hawaii|hawaiian"
    r"|aleutian|arabian|gulf|moscow|brasilia|brazil|argentina|africa|african|chamorro|samoa"
    r"|pakistan|indochina|indonesia|indonesian|israel|universal|mexico|mexican"
)
_ZONE_NAME = (
    r"(?:[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}\s+Time"
    rf"|(?i:(?:[a-z]+\s+){{0,2}}(?:{_ZONE_REGIONS})(?:\s+(?:standard|daylight|summer))?\s+time))\b"
)
# After a time, more words that give it a zone code does not read, never the phone's (find I4):
# a place's time with a small t ("New York time"), "Zulu" and "Z", "US Eastern", and a region's
# word a name may go on from.
_UNREAD_LONE = (
    rf"(?:(?-i:Zulu|zulu|ZULU)\b|(?i:u\.?s\.?)\s+{_REGION}\b"
    r"|(?-i:(?!(?:Local|The|This|That|These|Those|Same|Some|Any|Each|Every|Next|Last|First|At|By"
    r"|In|On|Our|Their|His|Her|Its|Phone|Device|No|Another|Much|Real|Military|Around)\b)"
    r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\s+time\b)"
)
# never after "in": "at 9:07 p.m. in Central Park" is a place
_UNREAD_REGION_RE = re.compile(
    # "21:07Z", never the end of a time to the second ("21:14:05Z", `_states_seconds`)
    r"(?:(?<![\d:])\d{1,2}:\d{2}|(?i:[ap]\.?m\b\.?))\s*(?P<utc>Z)(?![\w.])"
    # "E.S.T.", "E.T.", "EST5EDT", "NYC time"
    rf"|(?i:{_CLOCK_END})\s*(?P<z>"
    r"[(\[]?[ECMP]\.\s?(?:[SD]\.\s?)?T\b|[ECMP]ST\d[ECMP]DT\b|[A-Z]{2,4}\s+[Tt]ime\b"
    rf"|[(\[]?(?!(?i:{_ZONE})|{_LONE_ZONE}){_REGION}\b)"
)
_UNREAD_ZONE_RE = re.compile(
    rf"(?i:{_CLOCK_END}{_BEFORE_A_ZONE})(?P<z>{_OFFSET_ZONE}|{_UNREAD_LONE}"
    r"|(?i:utc|gmt|akst|akdt|[ecmp][sd]t|hst)\b|[ecmp]t\b"
    rf"|{_OTHER_ZONE}|{_ZONE_NAME})"
)
# "at 9:07 p.m., CT, on June 2": a zone or a person, so the time is not read
_MAYBE_ZONE_RE = re.compile(rf"(?i:{_CLOCK_END})\s*,\s*(?P<z>[ECMP]T)\b(?=\s*(?:[,.;)]|on\b|$))")
# "09:31:04 UTC", "9:31:04 p.m.", "09:31:04-04:00", "09:31:04 (UTC)", "09:31:04 Eastern Time":
# a.m./p.m. or a zone after a time to the second, in any syntax a zone is written in after a
# time, makes it a time of day, whatever word stands before it (`_states_seconds`; CodeRabbit
# on #265)
_ZONED_AFTER_RE = re.compile(
    r"\s*(?:(?i:[ap]\.?\s?m)\b|Z\b|[(\[]?\s*(?:"
    rf"(?i:{_ZONE_AT})|{_OFFSET_ZONE}"
    r"|(?i:utc|gmt|akst|akdt|[ecmp][sd]t|hst)\b|[ecmp]t\b"
    rf"|{_OTHER_ZONE}|{_ZONE_NAME}))"
)
# After a date only an offset, or a zone in brackets, counts: a capitalized word after a date
# may be a person ("On January 9, 2026, AST called").
_UNREAD_DATE_ZONE_RE = re.compile(
    rf"\s*,?\s*(?:in\s+)?(?:[(\[]?(?P<z>{_OFFSET_ZONE})"
    r"|[(\[]\s*(?P<z2>(?i:utc|gmt|akst|akdt|[ecmp][sd]t|hst|[ecmp]t)\b"
    rf"|{_OTHER_ZONE}|{_ZONE_NAME}|{_UNREAD_LONE})\s*[)\]])"
)


def unread_zone(text: str) -> str | None:
    """A zone written right after a time, or after a date, in the text (outside quoted words)
    that code does not read, or None."""
    plain = _unquoted(text)
    found = [m.group("z") for m in _UNREAD_ZONE_RE.finditer(plain)]
    for d in _DATE_RE.finditer(plain):
        m = _UNREAD_DATE_ZONE_RE.match(plain[d.end() :])
        if m is not None:
            found.append(m.group("z") or m.group("z2"))
    for z in found:
        if not re.fullmatch(rf"{_ZONE}|{_CITY}", z, re.IGNORECASE):
            return z
    m = _MAYBE_ZONE_RE.search(plain)
    if m is not None:
        return m.group("z")
    m = _UNREAD_REGION_RE.search(plain)
    return (m.group("utc") or m.group("z")) if m is not None else None


class StrayZone(Reject):
    """The claim names a zone other than the phone's, away from the range read."""


# A zone the claim names anywhere in its own words, whatever stands before it: "at 9:07 p.m. on
# March 9, 2026, Eastern", "(times in UTC)", "9:07 p.m. on March 9, 2026, New York time". A region's
# word alone counts only where nothing but a zone fits, and two letters ("CT") only in brackets
# or after "in", since they may be a person.
_STRAY_ZONE_RE = re.compile(
    rf"(?:(?<![\w'\u2019-])(?P<off>{_OFFSET_ZONE})"
    rf"|(?<![\w'\u2019-])(?P<z>(?!(?-i:[ECMP]T)\b)(?i:{_ZONE}))"
    rf"|(?:\b(?i:in)\s+|[(\[]\s*)(?P<town>{_CITY})"
    r"|(?:\b(?i:in)\s+|[(\[])(?P<two>[ECMP]T)\b"
    rf"|(?:(?:\b(?i:in(?:\s+the)?)\s+|[,(\[]\s*|(?:19|20)\d\d\s+)(?P<lone>{_REGION})"
    r"(?=\s*(?:$|[,.;:)\]]|(?i:zone)\b)))"
    r"|\b(?:19|20)\d\d\s*,?\s*[(\[]?(?P<city>(?i:zulu\b)|(?!(?:Local|The|This|That|Phone|Device)\b)"
    r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}\s+[Tt]ime\b)"
    rf"|\b(?P<name>(?i:(?:{_ZONE_REGIONS})(?:\s+(?:standard|daylight|summer))?\s+time)\b))"
)


def stray_zones(claim: str) -> list[str]:
    """Every time zone the claim's own words name, outside quoted words."""
    return [
        next(
            g
            for g in (m.group(k) for k in ("off", "z", "town", "two", "lone", "city", "name"))
            if g
        )
        for m in _STRAY_ZONE_RE.finditer(_unquoted(_nfc(claim)))
    ]


_ENDS_TIMED_RE = re.compile(rf"{_CLOCK_END}\s*$", re.IGNORECASE)
_ENDS_DATE_RE = re.compile(r"\b(?:19|20)\d\d\s*$")


def _zone_opt(name: str) -> str:
    """An optional zone right after a time: "11:11 a.m. EDT", "11:11 a.m. (EDT)"."""
    return rf"(?:{_BEFORE_A_ZONE}(?P<{name}>{_ZONE_AT})[)\]]?)?"


def _hm(off: timedelta | None) -> str:
    """'-04:00' for an offset of minus four hours."""
    if off is None:
        return "?"
    mins = int(off.total_seconds() // 60)
    return f"{'-' if mins < 0 else '+'}{abs(mins) // 60:02d}:{abs(mins) % 60:02d}"


def _offsets(t: datetime, tz: str) -> dict[int, timedelta | None]:
    """The offsets a wall-clock time has in tz, by fold: two the night the clocks go back, and
    none for a time they skip when they go forward."""
    z = ZoneInfo(tz)
    return {
        f: t.replace(fold=f, tzinfo=z).utcoffset()
        for f in (0, 1)
        if t.replace(fold=f, tzinfo=z).astimezone(UTC).astimezone(z).replace(tzinfo=None) == t
    }


def _instant(t: datetime, tz: str, want: timedelta | None) -> datetime:
    """t with the fold that makes it one instant in tz: the one at the offset the document
    writes ("EDT"), or its only one. Raises Reject when a clock change makes it two instants or
    none and the document's words do not pick one."""
    offsets = _offsets(t, tz)
    if want is not None:
        fold = next((f for f, off in offsets.items() if off == want), None)
        if fold is None:
            raise Reject(f"{t:%Y-%m-%d %H:%M} is not at UTC{_hm(want)} in {tz}: the clocks change")
        return t.replace(fold=fold)
    if len(set(offsets.values())) != 1:
        n = "two times" if offsets else "no time"
        raise Reject(f"{t:%Y-%m-%d %H:%M} is {n} in {tz}: the clocks change then")
    return t.replace(fold=0)


def zone_offset(zone: str, at: datetime) -> timedelta:
    """The UTC offset a zone the document writes means at this wall-clock time."""
    z = WRITTEN_ZONES[" ".join(zone.split()).casefold()]
    if isinstance(z, timedelta):
        return z
    return at.replace(tzinfo=ZoneInfo(z)).utcoffset() or timedelta(0)


def written_zone(as_written: str, claim: str = "") -> str | None:
    """The zone the range's own words give its times in, or None when they give none. Only a
    zone right after a time ("11:11 a.m. EDT", "noon (ET)") or a date ("March 3, 2026 (UTC)")
    counts, and so does one the claim writes right after the range's words ("... 11:11 a.m."
    then " EDT" in the claim). Raises Reject when they give more than one, or a zone right after
    a time that code does not read ("pdt", "UTC+3", "BST"): the range is then never read in the
    phone's zone instead."""
    plain = _unquoted(as_written)
    unread = unread_zone(plain)
    if unread is not None:
        raise Reject(f"the range writes a time zone code does not read ({unread!r})")
    found = [m.group("z") for m in _TIMED_ZONE_RE.finditer(plain)]
    for d in _DATE_RE.finditer(plain):
        zm = _DATE_ZONE_RE.match(plain[d.end() :])
        if zm is not None:
            found.append(zm.group("z") or zm.group("z2"))
    text, words = _nfc(claim), _nfc(as_written.strip())
    timed = _ENDS_TIMED_RE.search(words)
    dated = _ENDS_DATE_RE.search(words)
    reads_on = not found and (timed or dated)
    i = text.find(words) if words else -1
    while i >= 0:
        rest = text[i + len(words) :]
        # Checked even when the model's words give a zone: they may stop inside one the claim
        # writes, "On January 9, 2026 UTC" in "On January 9, 2026 UTC+3" (Codex on #150).
        unread = unread_zone(words + rest[:40])
        if unread is not None:
            raise Reject(f"the claim writes a time zone code does not read ({unread!r})")
        zm = None
        if reads_on:
            zm = (
                re.match(rf"{_BEFORE_A_ZONE}(?P<z>{_ZONE_AT})", rest, re.IGNORECASE)
                if timed
                else _DATE_ZONE_RE.match(rest)
            )
        if zm is not None:
            found.append(zm.group("z") or (zm.groupdict().get("z2") or ""))
        i = text.find(words, i + 1)
    if len({str(WRITTEN_ZONES[" ".join(z.split()).casefold()]) for z in found}) > 1:
        raise Reject("the range names more than one time zone")
    return found[0] if found else None


def _written_zone_spans(as_written: str, claim: str) -> list[tuple[int, int]]:
    """Where in `_nfc(claim)` the zone words `written_zone` reads for these range words stand:
    each zone inside the range's words wherever they stand in the claim, and one the claim
    writes right after them when the words give none."""
    text, words = _nfc(claim), _nfc(as_written.strip())
    if not words:
        return []
    inner = _unquoted(words)
    own = [m.span("z") for m in _TIMED_ZONE_RE.finditer(inner)]
    for d in _DATE_RE.finditer(inner):
        zm = _DATE_ZONE_RE.match(inner[d.end() :])
        if zm is not None:
            g = "z" if zm.group("z") else "z2"
            own.append((d.end() + zm.start(g), d.end() + zm.end(g)))
    timed = _ENDS_TIMED_RE.search(words)
    reads_on = not own and (timed or _ENDS_DATE_RE.search(words))
    spans: list[tuple[int, int]] = []
    i = text.find(words)
    while i >= 0:
        spans += [(i + a, i + b) for a, b in own]
        if reads_on:
            rest = text[i + len(words) :]
            zm = (
                re.match(rf"{_BEFORE_A_ZONE}(?P<z>{_ZONE_AT})", rest, re.IGNORECASE)
                if timed
                else _DATE_ZONE_RE.match(rest)
            )
            if zm is not None:
                g = "z" if zm.group("z") else "z2"
                at = i + len(words)
                spans.append((at + zm.start(g), at + zm.end(g)))
        i = text.find(words, i + 1)
    return spans


@dataclass(frozen=True)
class _DateMention:
    month: int
    day: int
    year: int | None


def date_mentions(text: str) -> list[_DateMention]:
    out: list[_DateMention] = []
    for m in _DATE_RE.finditer(text):
        mon1 = _MONTHS[m.group(1).lower()]
        y_end = int(m.group(6)) if m.group(6) else None
        y1 = int(m.group(3)) if m.group(3) else y_end
        out.append(_DateMention(mon1, int(m.group(2)), y1))
        if m.group(5):
            mon2 = _MONTHS[m.group(4).lower()] if m.group(4) else mon1
            out.append(_DateMention(mon2, int(m.group(5)), y_end or y1))
    for m in _NUM_DATE_RE.finditer(text):
        out.append(_DateMention(int(m.group(1)), int(m.group(2)), int(m.group(3))))
    return out


def time_mentions(text: str) -> list[time]:
    out: list[time] = []
    taken: set[int] = set()  # where a bare first hour was read, never also as 24-hour time
    for m in _TIME_RE.finditer(text):
        t = _clock(m.group(1), m.group(2), m.group(3))
        if t is None:
            continue
        lead = max(0, m.start() - 40)
        bare = _BARE_HOUR_RE.search(text[lead : m.start()])
        if bare is not None:
            first = _clock(bare.group(1), bare.group(2), m.group(3))
            if first is not None and first < t:
                out.append(first)
                taken.add(lead + bare.start(1))
        out.append(t)
    for m in _TIME24_RE.finditer(text):
        if m.start() in taken:
            continue  # "between approximately 2:06 and 2:22 p.m.": 2:06 p.m., not 02:06
        out.append(time(int(m.group(1)), int(m.group(2))))
    if _has_word(text, "midnight"):
        out.append(time(0, 0))
    if _has_word(text, "noon"):
        out.append(time(12, 0))
    return out


def _clock(h: str | None, mi: str | None, ap: str | None, word: str | None = None) -> time | None:
    """A time of day as written, or None when it is not one plain time. "midnight" is None:
    it may be the start or the end of the day."""
    if word is not None:
        return time(12, 0) if word.lower() == "noon" else None
    if h is None or ap is None:
        return None
    hour, minute = int(h), int(mi or 0)
    if not 1 <= hour <= 12 or minute > 59:
        return None
    return time((hour % 12) + (12 if ap.lower().startswith("p") else 0), minute)


def _clock_re(p: str, ap_optional: bool = False) -> str:
    q = "?" if ap_optional else ""
    return (
        rf"(?:(?P<{p}h>\d{{1,2}})(?::(?P<{p}m>\d{{2}}))?\s*(?P<{p}ap>a\.?m\.?|p\.?m\.?){q}(?![a-z])"
        rf"|(?P<{p}w>noon|midnight)\b)"
    )


# "between 9 and 11 p.m.", "from 9 p.m. to 11 p.m.", "between noon and 2 p.m.". "about" (or
# "approximately", "around") right after "between" or "from" makes both ends approximate,
# right before the second time only that end: `_range_approx`.
_RANGE_TIME = (
    rf"\b(?:between|from)\s+(?P<aab>{_ABOUT_W}\s+)?{_clock_re('a', ap_optional=True)}\s*"
    rf"(?:and|to|until|till|through|thru|-|–)\s*(?P<bab>{_ABOUT_W}\s+)?{_clock_re('b')}"
)
_RANGE_TIME_RE = re.compile(_RANGE_TIME, re.IGNORECASE)


def _time_range(m: re.Match[str]) -> tuple[time, time] | None:
    """The two times of a _RANGE_TIME match, or None when they are not a plain range on one
    day: midnight, an end not after the start (it may cross midnight), or a bare first hour
    that cannot take the end's a.m. or p.m. ("between 11 and noon")."""
    end = _clock(m.group("bh"), m.group("bm"), m.group("bap"), m.group("bw"))
    if end is None:
        return None
    if m.group("aw") is not None:
        start = _clock(None, None, None, m.group("aw"))
    else:
        start = _clock(m.group("ah"), m.group("am"), m.group("aap") or m.group("bap"))
    if start is None or start >= end:
        return None
    return start, end


# Quoted words: "...", “...”, ‘...’ and '...' (an apostrophe inside a word opens or closes
# no quote).
_QUOTE_SPAN_RE = re.compile(
    r"\"[^\"\n]*\"|“[^”\n]*”"
    r"|‘(?:[^’\n]|(?<=\w)’(?=\w))*’"  # 'I’ll': an apostrophe inside a word closes nothing
    r"|(?<!\w)'(?:[^'\n]|(?<=\w)'(?=\w))*'(?!\w)"
)


_AND_AGAIN_RE = re.compile(r"[\s,;]*(?:(?:and|then|again|also|later)[\s,;]+)+", re.IGNORECASE)


def _quoted_in_part(claim_text: str, quoted: str) -> bool:
    """True when the claim quotes these words only within a longer quote ("(quote) later"), or in a
    quote inside a quote ('DIAZ said "(quote)"'). Whoever wrote the whole need not have written the
    part, and somebody else's shorter message holds it alone (the bots' reviews of #404)."""
    text, said = _flat(_nfc(claim_text)), _flat(_nfc(quoted.strip()))
    whole = re.compile(rf"(?<!\w){re.escape(said)}(?!\w)")  # "ok" is not a part of "look"
    spans = [q for m in _QUOTE_SPAN_RE.finditer(text) if said in (q := m.group(0)[1:-1])]
    longer = [q for q in spans if re.search(r"\w", whole.sub(" ", q, count=1))]
    inner = re.compile(rf"[\"“”‘’'][ ]?{re.escape(said)}")
    return bool(longer) and (len(longer) == len(spans) or any(inner.search(q) for q in longer))


def _unquoted(text: str) -> str:
    """The text with quoted words blanked out, same length, so a time in a quoted message
    ("meet me at noon") is not read as when something happened. A quote a line break wraps
    is one quote, as the readers of the quote itself take it (`_flat`; CodeRabbit on #265);
    the text outside quotes keeps its line breaks."""
    out = list(text)
    for m in _QUOTE_SPAN_RE.finditer(re.sub(r"\s", " ", text)):
        out[m.start() : m.end()] = " " * (m.end() - m.start())
    return "".join(out)


def _stated_years(*texts: str) -> set[int]:
    """The years the texts write outside quoted words. A year in a quoted message ("back in
    2025") is the message's, never the year of a date the claim leaves without one
    (CodeRabbit on #265). Beside a year the texts write as one, anything else that may be a year
    counts too ("the 2025 seizure", "30MAY25", "last year"; `year_words`): a date with no year is
    read only where one year is stated."""
    sure, maybe = set(), set()
    for raw in texts:
        whole = year_words.plain(raw)
        maybe |= year_words.others(whole)
        text = _unquoted(whole)
        for m in _ANY_YEAR_RE.finditer(text):
            before = text[: m.start()]
            if not _DAY_LEAD_RE.search(before) and (
                _NO_YEAR_RE.match(text, m.end()) or _DIGITS_LEAD_RE.search(before)
            ):
                continue
            if "@" in re.split(r"\s", before)[-1] + re.split(r"\s", text[m.end() :], maxsplit=1)[0]:
                continue  # a handle or an address
            maybe.add(int(m.group(1)))
            if _YEAR_LEAD_RE.search(before) or _ISO_REST_RE.match(text, m.end()):
                sure.add(int(m.group(1)))
    return maybe if sure else set()


def _names_unquoted(text: str, names: Iterable[str]) -> str:
    """The text with the quotation marks around a party's name blanked and the name kept
    ('the GroupMe user "DFIR Two"'), same length. Any other quoted span is kept whole."""
    want = {_nfc(n).strip().casefold() for n in names if n and n.strip()}

    def name(m: re.Match[str]) -> str:
        inner = m.group(0)[1:-1]
        return f" {inner} " if _nfc(inner).strip().casefold() in want else m.group(0)

    return _QUOTE_SPAN_RE.sub(name, text)


_QUOTE_MARKS = "\"“”‘’'"


def _flat(text: str) -> str:
    """The text with each line break or other whitespace character as one space, same length,
    so a quote a PDF wrapped over two lines is still one quoted span (Codex on #160)."""
    return re.sub(r"\s", " ", text)


def _both(words: str, other: str) -> str:
    """Why an answer that names both a person and something else is refused."""
    return f"{words!r} names both a person the expert created and {other}; never pick one"


def _lowered(words: str, what: str) -> str:
    """Why words that write a name in capitals in lower case are refused
    (core/identity/aliases.in_lower_case)."""
    return (
        f"{words!r} writes {what} in lower case: a term the document defines in capitals is read"
        " only in capitals, as the same words in lower case may be an ordinary word"
    )


def unquoted_time_quote(claim_text: str, p: _ProposalOut) -> tuple[_ProposalOut, str | None]:
    """A call's time range with quoted_text when the claim quotes nothing at all, and the note
    saying the words were dropped. A model may copy the claim's own sentence there ("At about
    11:50 p.m. ... VARGA called ODUM"): a call holds no words, so the record_time check of a
    call rests on its parties, app and time, never on words, and the words are dropped, and
    noted, rather than refusing the time range. Nothing else changes: a claim that quotes
    anything (straight, curly or single quotes) keeps the rule that the words lie inside its
    quotes, a message's time range is picked by its words and still needs them, and every
    other template that takes words keeps its own rule for them (a sender's and a meaning's
    lie inside the claim's quotes; a contact's saved name or a weekday is written in the
    claim)."""
    words = p.quoted_text.strip()
    if (
        p.template_id != "record_time"
        or CALL_CHANNEL not in {c.strip().casefold() for c in p.channels}
        or not words
        or _QUOTE_SPAN_RE.search(_flat(_nfc(claim_text)))
        or any(q in claim_text for q in '"“”„')
    ):
        return p, None
    note = (
        f"quoted_text {words!r} dropped: the claim quotes no words, and a call's time range"
        " does not rest on any"
    )
    return p.model_copy(update={"quoted_text": ""}), note


def _without_claims_comma(words: str, text: str) -> str:
    """The quoted words without a comma that ends them right before the closing mark: in
    '"Yep, ready when needed," shows that ...' the comma is the claim's own punctuation (a
    closing mark goes after a comma in American usage), not the message's. Dropping it only
    shortens words the claim writes inside its quotes, so they stay verbatim from the claim, and
    a message that does end in the comma still holds them. Any other end is kept as written."""
    w = words.strip()
    if not w.endswith(",") or w.endswith(",,"):
        return w
    flat = _flat(_nfc(text))
    spans = [m.group(0) for m in _QUOTE_SPAN_RE.finditer(flat)]
    if not any(span[1:-1].rstrip().endswith(_flat(_nfc(w))) for span in spans):
        return w
    return w[:-1].rstrip()


# What may stand in a quoted span beside the words the rows read: the claim's own sentence
# punctuation, or a dash or an apostrophe standing alone (Claude duet on #312).
_QUOTE_PUNCT = ".,;:"
_LONE_MARKS = frozenset({"-", "\u2013", "\u2014", "'", "\u2019"})


def _quote_left_unread(inner: str, read: Collection[str]) -> bool:
    """True when a quoted span's inner text (without its own marks) holds anything no row
    reads. One occurrence of one read quote (`read`, case-folded with its spaces made single)
    is blanked, whichever leaves least; what is left may be only whitespace, the claim's own
    sentence punctuation (`_QUOTE_PUNCT`) or a dash or an apostrophe standing alone. Anything
    else, a word, a digit, an emoji, "$" or an arrow, is a quoted phrase no row reads. A
    message holds a row's words once, so a span writing them twice holds the claim (overseer
    probe on #354), and so does a span joining two rows' words, which one record may pass
    (the two-quote rule's reason). A span no row reads at all holds whenever it holds
    anything: fails closed."""

    def unread(left: str) -> bool:
        return any(t.strip(_QUOTE_PUNCT) not in ("", *_LONE_MARKS) for t in left.split())

    span = " ".join(_nfc(inner).casefold().split())
    return unread(span) and all(unread(span.replace(q, " ", 1)) for q in read if q)


def _name_key(x: str) -> str:
    """A name read without case, spaces or punctuation, to tell a quoted party's name."""
    return re.sub(r"[\W_]+", "", _nfc(x).casefold())


def _in_quotes(value: str, text: str) -> bool:
    """True when the value lies inside one quoted span of the text: words the claim quotes,
    not words it uses itself ("call" in "placed a Telegram call")."""
    v = _flat(_nfc(value.strip())).strip(_QUOTE_MARKS).strip()
    spans = _QUOTE_SPAN_RE.finditer(_flat(_nfc(text)))
    return bool(v) and any(v in m.group(0)[1:-1] for m in spans)


def _date_stated(d: date, mentions: list[_DateMention], years: set[int]) -> bool:
    for m in mentions:
        if (m.month, m.day) != (d.month, d.day):
            continue
        if (m.year == d.year) if m.year is not None else (d.year in years):
            return True
    return False


# "to midnight on March 13", "until 12 a.m., March 13", "through March 13 at midnight": the
# words end the range at the midnight that starts a day
_TO_MIDNIGHT_RE = re.compile(
    r"(?:\b(?:to|until|till|through|thru)\s+|[-\u2013\u2014]\s*)"
    # the day before "at midnight" is one date in the date grammar ("Mar. 13, 2026",
    # "Friday, March 13", "3/13/2026"), never free words
    rf"(?:(?P<before>(?:(?:{_WD_RE}),?\s+)?(?:(?:{_MONTH_RE})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?"
    r"(?:,?\s+\d{4})?|\d{1,2}/\d{1,2}/\d{4})),?\s+at\s+)?"
    r"(?:midnight\b|12(?::00)?\s*a\.?m\.?(?![a-z])|00:00\b)"
    r"(?P<after>[^;:]{0,30})",
    re.IGNORECASE,
)


def _ends_at_midnight_of(text: str, d: date, years: set[int]) -> bool:
    """True when the words end a range at midnight with day d named right beside it."""
    for m in _TO_MIDNIGHT_RE.finditer(text):
        if m.group("before"):
            beside = m.group("before")  # "through March 13 at midnight"
        else:
            beside = re.sub(r"^,?\s*(?:on\s+)?", "", m.group("after"))  # "midnight on March 13"
            if not re.match(r"(?:[A-Za-z]+,?\s+)?(?:[A-Za-z]+\.?\s+\d|\d)", beside):
                continue
        if _date_stated(d, date_mentions(beside)[:1], years):
            return True
    return False


_WD_BEFORE_RE = re.compile(rf"\b({_WD_RE}),?\s+$", re.IGNORECASE)
# "two days after", "shortly after": the range is offset from the date by words code does
# not read
_OFFSET_AFTER_RE = re.compile(
    r"\b(?:minutes?|hours?|days?|nights?|weeks?|months?|years?|shortly|soon|"
    r"right|just|immediately|sometime|long)\s+after\s+$",
    re.IGNORECASE,
)


def _weekday_judgements(text: str, years: set[int]) -> Iterator[tuple[tuple[int, int], bool]]:
    """Each weekday `weekday_mismatch` compares with a date it resolves: the weekday's span
    in `text`, and whether it is wrong. A date whose year is not plain is not judged, so its
    weekday is not listed."""
    for m in _DATE_RE.finditer(text):
        # the whole prefix, so any run of white space (a line break and an indent) between the
        # weekday and its date still reads as "right before" (Claude duet on 1af1b61, #332)
        wd = _WD_BEFORE_RE.search(text[: m.start()])
        if wd is None:
            continue
        y = int(m.group(3) or m.group(6) or 0) or (next(iter(years)) if len(years) == 1 else 0)
        if not y:
            continue
        try:
            d = date(y, _MONTHS[m.group(1).lower()], int(m.group(2)))
        except ValueError:
            yield wd.span(1), True
            continue
        yield wd.span(1), _WEEKDAYS.index(wd.group(1).lower()) != d.weekday()


def weekday_mismatch(text: str, years: set[int]) -> bool:
    """True when the text gives a weekday beside a date ("Tuesday, March 3, 2025") that is
    not that date's weekday. A date whose year is not plain is not judged."""
    return any(wrong for _, wrong in _weekday_judgements(text, years))


# What may stand right before a weekday that is its date's own: the start of a sentence, a word
# that places the claim's act on that day, or a clock time. A closed list, so a weekday listed
# with another ("Monday and Tuesday, April 24, 2023") is never read as that date's alone.
_DATE_LEAD_RE = re.compile(
    r"(?:^|[.!?;:]|[ap]\.?m\.?,?|\b(?:on|of|about|around|since|by|from|until|before|after|dated|"
    r"the|that))\s*$",
    re.IGNORECASE,
)


def wrong_dates(claim: str) -> list[tuple[str, date]]:
    """The dates a claim writes with the wrong weekday ("Tuesday, April 24, 2023", a Monday), in
    its own words (rule 1c, rules 0.9.0). Only a weekday right before one full date with its own
    year, outside quoted words, whose lead is on `_DATE_LEAD_RE`; and none when the claim also
    names the day of the week that date was, which may be the claim correcting it."""
    text = _unquoted(_flat(_nfc(claim)))
    out: dict[str, date] = {}
    for m in _DATE_RE.finditer(text):
        wd = _WD_BEFORE_RE.search(text[: m.start()])
        if wd is None or m.group(3) is None or m.group(5) is not None:
            continue
        raw = text[wd.start() : m.end()]
        got = written_date(raw)
        if (
            got is not None
            and got[1] < date.max  # its range ends on the next day, and there is none
            and wrong_weekday(raw)
            and _DATE_LEAD_RE.search(text[: wd.start()])
            and not re.search(rf"\b{got[1]:%A}s?\b", text, re.IGNORECASE)
        ):
            out[raw] = got[1]
    return list(out.items())


def _date_row(raw: str, written: date) -> Proposal:
    """The row the calendar check reads. Its window is the day in UTC: no record is compared
    with it, so no phone's zone is read into it."""
    day = datetime.combine(written, time(0))
    window = local_window(day, day + _DAY, "UTC", raw)
    return Proposal("claim_date", {"window": window}, code_made=True)


def _near(t: datetime, times: list[time]) -> bool:
    for x in times:
        cand = t.replace(hour=x.hour, minute=x.minute, second=0, microsecond=0)
        for c in (cand - timedelta(days=1), cand, cand + timedelta(days=1)):
            if abs(t - c) <= TIME_SLACK:
                return True
    return False


def _near_a_stated_instant(
    t: datetime, times: list[time], mentions: list[_DateMention], years: set[int]
) -> bool:
    """True when t is within the slack of a stated time on a stated date ("May 2 at 12:01
    a.m."), as one instant, so a start on the day before counts only when the slack around
    that instant crosses midnight (Codex on #169)."""
    for m in mentions:
        for y in [m.year] if m.year is not None else sorted(years):
            try:
                d = date(y, m.month, m.day)
            except ValueError:
                continue
            for x in times:
                at = datetime.combine(d, x.replace(tzinfo=None), tzinfo=t.tzinfo)
                if abs(t - at) <= TIME_SLACK:
                    return True
    return False


# A month, or a run of months, with its year: "in May 2023", "In April and May 2023",
# "during April through June 2023". Only after "in", "during" or "throughout" (or at the
# start), so "early May 2023", "before May 2023", "between April and June 2023" and a day
# first ("1 May 2023") are not read as whole months.
_MONTH_RUN_RE = re.compile(
    rf"(?:^|\b(?:in|during|throughout)\s+)(?:the\s+months?\s+of\s+)?"
    rf"(?P<run>(?:{_MONTH_RE})\.?(?:\s*(?:,\s*and|,|and|through|thru|to|-|–)\s*(?:{_MONTH_RE})\.?)*)"
    r"\s*,?\s+(?P<y>(?:19|20)\d\d)\b(?!\s*[-–/]\s*\d)",
    re.IGNORECASE,
)
# whole words: "to" is no join inside "October"
_MONTH_JOIN_RE = re.compile(
    r"\s*(,\s*and\b|,|\band\b|\bthrough\b|\bthru\b|\bto\b|-|–)\s*", re.IGNORECASE
)
# "in 2023", "during 2023": the whole year
_YEAR_RUN_RE = re.compile(
    r"(?:^|\b(?:in|during|throughout)\s+)(?:the\s+year\s+)?(?P<y>(?:19|20)\d\d)\b(?!\s*[-–/]\s*\d)",
    re.IGNORECASE,
)
# Any month with a year, or a year after "in", "during" or "throughout", that is not part of a
# date code reads: the claim is dated by it, so some time range must test it (coverage_gap).
_MONTH_YEAR_RE = re.compile(rf"\b(?:{_MONTH_RE})\.?\s*,?\s+(?:19|20)\d\d\b", re.IGNORECASE)
# A day the claim dates by its distance from another ("Two days before the BURGLARY", "the
# day after the meeting", "the next morning", "later that night"): the claim is dated, so some
# time range must test it (coverage_gap), even when the act it counts from is no defined event.
_N_WORD = r"(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|a\s+few|several)"
_UNIT = r"(?:days?|nights?|weeks?|months?|hours?|mornings?|evenings?)"
_RELATIVE_DAY_RE = re.compile(
    rf"\b(?:{_N_WORD}\s+{_UNIT}\s+(?:before|after|earlier|later|prior\s+to|following)"
    r"|the\s+(?:day|night|morning|evening|afternoon|week|month)\s+(?:before|after|of|following)"
    r"|the\s+(?:next|following|previous|prior|same)\s+(?:day|night|morning|evening|afternoon|week|month)"
    r"|(?:earlier|later)\s+(?:that|the\s+same)\s+(?:day|night|morning|evening|afternoon|week))\b",
    re.IGNORECASE,
)


def months_stated(text: str) -> tuple[datetime, datetime] | None:
    """The whole months (or year) the text states as one run, wall clock, end exclusive:
    "In April and May 2023" is April 1, 2023 to June 1, 2023; "in 2023" is all of 2023. None
    when the text states a date, a time of day, a part of a month, an open or offset range,
    months that leave a gap ("April and June 2023") or "or", or no month or year this way."""
    plain = _unquoted(text)
    if date_mentions(plain) or _ANY_TIME_RE.search(plain) or _NUM_DATE_RE.search(plain):
        return None
    if _PART_OF_DAY_RE.search(plain) or _OPEN_WORDS_RE.search(plain):
        return None
    if re.search(r"\b(?:or|between|from|except|other\s+than)\b", plain, re.IGNORECASE):
        return None
    months: set[tuple[int, int]] = set()
    runs = list(_MONTH_RUN_RE.finditer(plain))
    for m in runs:
        y = int(m.group("y"))
        names = _MONTH_JOIN_RE.split(m.group("run"))
        # names alternates month, joiner, month, ...
        prev: int | None = None
        joiner = ""
        for part in names:
            word = part.strip().rstrip(".").lower()
            if word in _MONTHS:
                mon = _MONTHS[word]
                if prev is not None and joiner in ("through", "thru", "to", "-", "–"):
                    if mon < prev:
                        return None
                    months.update((y, k) for k in range(prev, mon + 1))
                else:
                    months.add((y, mon))
                prev = mon
            else:
                joiner = " ".join(word.split()).replace(", ", ",")
    if not runs:
        years = list(_YEAR_RUN_RE.finditer(plain))
        if len(years) != 1 or _MONTH_YEAR_RE.search(plain):
            return None
        y = int(years[0].group("y"))
        return datetime(y, 1, 1), datetime(y + 1, 1, 1)
    if len(_MONTH_YEAR_RE.findall(plain)) != len(runs):
        return None  # a month and year written another way beside the run
    if not months:
        return None
    first, last = min(months), max(months)
    run = []
    y, mo = first
    while (y, mo) <= last:
        run.append((y, mo))
        y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    if set(run) != months:
        return None  # "April and June 2023": May is not stated
    after = (last[0] + 1, 1) if last[1] == 12 else (last[0], last[1] + 1)
    return datetime(first[0], first[1], 1), datetime(after[0], after[1], 1)


def _tested(template_id: str) -> bool:
    """True when a check reads the template's rows (an unknown or unnamed template counts as
    read, so it is held to every rule); False for an event, a meaning or a role, which only an
    expert carries."""
    t = TEMPLATES.get(template_id)
    return t is None or bool(t.checks)


def check_window(
    start: datetime,
    end: datetime,
    as_written: str,
    claim: str,
    para: str,
    template_id: str = "",
) -> None:
    """The time range must say what the document says. Raises Reject otherwise.

    - Its dates must be dates the claim states (with a year the claim or paragraph states).
      "before X" may leave the start open and end at X; "after X" may leave the end open and
      starts at midnight the day after X ("on or after X" and "since X" start on X).
      For no_contact, "first ... on X" leaves the start open too.
    - With a time of day in the range's own words, each closed end is within 15 minutes of a
      stated time. Without one, the range is whole days (midnight to midnight).
    - For a template a check reads (`_tested`), no time stated to the second, which a range in
      minutes does not test. An event's or a meaning's range has no check: the expert who
      carries it reads the seconds (Claude review on #265).
    """
    if end <= start:
        raise Reject("window ends before it starts")
    # a quote that wraps a line is still a quote (CodeRabbit on #265)
    if _tested(template_id) and _states_seconds(_unquoted(_flat(_nfc(claim)))):
        # "at 9:21:45 a.m.": a range in whole minutes would pass a message at 9:21:10
        raise Reject(
            "the claim states a time to the second, which a range in minutes does not test"
        )
    if end - start > timedelta(days=MAX_WINDOW_DAYS):
        raise Reject(f"window longer than {MAX_WINDOW_DAYS} days")
    # A date, a year, a time or a weekday in quoted words is the message's, never one the
    # claim states: a range on a quoted date would test the claim on the wrong day (CodeRabbit
    # on #265).
    raw_written, as_written = as_written, _unquoted(as_written)
    mentions = date_mentions(as_written) + date_mentions(_unquoted(claim))
    years = _stated_years(raw_written, claim, para)
    if not years:
        raise Reject("the document states no year for this range")
    times = time_mentions(as_written)
    low = as_written.lower()
    open_start = any(_has_word(low, w) for w in OPEN_START) or (
        # "first made contact on March 12" says nothing came before it: only for no_contact
        template_id == "no_contact" and _has_word(low, "first")
    )
    open_end = any(_has_word(low, w) for w in OPEN_END)

    for rm in _RANGE_TIME_RE.finditer(as_written):
        # "between 9 and 11 p.m.": the start is near 9 p.m. and the end near 11 p.m., not
        # both near either one
        rng = _time_range(rm)
        if rng is None:
            raise Reject("the stated time range is not a plain range on one day")
        if not open_start and not _near(start, [rng[0]]):
            raise Reject("window start is not near the start of the stated time range")
        if not open_end and not _near(end, [rng[1]]):
            raise Reject("window end is not near the end of the stated time range")
    # "after March 3" leaves March 3 out: the range starts at midnight on March 4. "on or
    # after" and "since" keep the day itself.
    # a weekday in quoted words is the message's: read with the claim's own year, a quoted
    # "Monday, March 11" would refuse a true range (CodeRabbit on #265)
    if weekday_mismatch(as_written, years) or weekday_mismatch(_unquoted(_flat(claim)), years):
        raise Reject("a weekday the document gives is not that date's weekday")
    months = months_stated(as_written)
    if months is not None and not times:
        # "In April and May 2023" is April 1 to June 1: exactly the months the words state,
        # never one of them (narrower, for a count or an absence) or a month between two
        # stated ones (wider, for an event).
        if (start, end) != months:
            raise Reject("a range of whole months is the months the words state, first to last")
        # "May 2023" copied from "In April and May 2023" is the claim's run cut short: the
        # range is the whole run the claim writes around the words, never part of it.
        # The words are found in the claim as written, quotes kept, and the runs are read with
        # quotes masked; masking keeps the offsets ('May "the busy month" 2026'; CodeRabbit on
        # #265).
        words = _flat(_nfc(raw_written.strip()))
        flat_claim = _flat(_nfc(claim))
        plain_claim = _unquoted(flat_claim)
        at = flat_claim.find(words) if words else -1
        while at >= 0:
            begin, stop = at, at + len(words)
            for run in _MONTH_RUN_RE.finditer(plain_claim):
                if run.start() < at + len(words) and at < run.end():
                    if months_stated(run.group(0)) != months:
                        raise Reject(
                            "the words are cut from a longer run of months the claim states"
                        )
                    stop = max(stop, run.end())
                    begin = min(begin, run.start())
            month = _MONTH_WORD_RE.search(plain_claim, begin)
            if _tested(template_id) and month is not None:
                other = touching_words.before_a_month(plain_claim, month.start())
                other = other or touching_words.after_a_date(plain_claim, stop)
                other = other or own_date.another_acts_date(plain_claim, month.start(), stop)
                if other is not None:
                    raise Reject(f"code does not read {other!r} beside the month")
            at = flat_claim.find(words, at + 1)
        return
    _check_ends(start, end, as_written, template_id, years, times, mentions, open_start, open_end)
    if _tested(template_id):
        _check_days(start, end, raw_written, claim, years, template_id, open_start, open_end)


def _check_ends(
    start: datetime,
    end: datetime,
    as_written: str,
    template_id: str,
    years: set[int],
    times: list[time],
    mentions: list[_DateMention],
    open_start: bool,
    open_end: bool,
) -> None:
    """check_window's rules on a range of dates and times: each end is one the claim states."""
    last = end - timedelta(microseconds=1)
    after = []
    for m in _DATE_RE.finditer(as_written):
        head = as_written[: m.start()]
        wd = _WD_BEFORE_RE.search(head)
        if wd is not None:
            head = head[: wd.start()]  # "after Monday, March 3"
        if not re.search(r"\bafter\s+$", head, re.IGNORECASE):
            continue
        if _OFFSET_AFTER_RE.search(head):
            raise Reject("a range offset from a date ('two days after') is not read")
        if re.search(r"\bon\s+(?:or|and)\s+after\s+$", head, re.IGNORECASE):
            continue
        y = int(m.group(3) or m.group(6) or 0) or None
        after.append(_DateMention(_MONTHS[m.group(1).lower()], int(m.group(2)), y))
    if _tested(template_id) and not (after or open_start or open_end):
        # "On March 12, 2026 and on March 13, 2026" kept as the words of a range over March 12
        # alone: a date the range's words state that its bounds leave out is a day no check
        # tests (CodeRabbit on #265)
        days = [
            start.date() + timedelta(days=i) for i in range((last.date() - start.date()).days + 1)
        ]
        if end.time() == time(0, 0) and _ends_at_midnight_of(as_written, end.date(), years):
            # "from 10 p.m. on March 12 to midnight on March 13": a range whose words end it at
            # midnight on a day may end at the midnight that starts that day (CodeRabbit on
            # #265). Nothing else does: "at 11:50 p.m. on March 12 and on March 13", "from
            # 11:55 p.m. on March 12 to 2 a.m. on March 13" and a range of whole days ("On
            # March 12 and on March 13") still need March 13 inside
            days.append(end.date())
        for m in date_mentions(as_written):
            if not any(_date_stated(d, [m], years) for d in days):
                raise Reject("the range's words state a date its bounds leave out")
    if after and not times:
        if start.time() != time(0, 0) or not _date_stated(
            start.date() - timedelta(days=1), after, years
        ):
            raise Reject("a range 'after' a date starts at midnight the day after it")
    elif not open_start:
        # "at approximately 12:01 a.m. on May 2" starts a few minutes before midnight on May 1:
        # a start near a stated time may fall on the day before the date it is near.
        if not _date_stated(start.date(), mentions, years) and not (
            _near_a_stated_instant(start, times, mentions, years)
        ):
            raise Reject(f"window start {start.date()} is not a date the claim states")
        if times and not _near(start, times):
            raise Reject("window start is not near a time the range states")
    if not times and start.time() != time(0, 0):
        raise Reject("a range with no time of day must start at midnight")

    if times and (open_start or open_end):
        # "before 9 a.m. on May 7", "after 10:00 a.m. on May 7": one stated day, cut at the
        # time (validation fill c). The open side ends at that day's midnight, never further:
        # a model's end on May 20 would let a record on May 15 pass an event claim.
        day = start.date()
        if last.date() != day or not _date_stated(day, mentions, years):
            raise Reject("an open range with a time of day stays on one stated day")
        if open_start and not _near(start, times) and start.time() != time(0, 0):
            raise Reject("an open start with a time of day is that day's midnight or a stated time")
        if open_end and not _near(end, times) and end != datetime.combine(day, time(0)) + _DAY:
            raise Reject("an open end with a time of day is that day's midnight or a stated time")
    if open_end:
        return
    if times:
        if not _near(end, times):
            raise Reject("window end is not near a time the range states")
        if not (
            _date_stated(last.date(), mentions, years)
            or _date_stated(start.date(), mentions, years)
        ):
            raise Reject("window end is not on a date the claim states")
        return
    if end.time() != time(0, 0):
        raise Reject("a range with no time of day must end at midnight")
    if _date_stated(last.date(), mentions, years):
        return
    if open_start and _date_stated(end.date(), mentions, years):
        return  # "before March 12": ends at the start of March 12
    raise Reject(f"window end {last.date()} is not a date the claim states")


# after the second number of "March 18, 2026 and 2 a.m.": an hour or a count, not a day
_NOT_THAT_DAY_RE = re.compile(
    rf"\s*(?:[ap]\.?m\b|o'clock\b|(?:{_ZONE}))|\s+(?:[\w-]+\s+)?"
    r"(?:calls?|i?messages?|texts?|times|minutes?|seconds?|hours?|people|photos?|e-?mails?)\b",
    re.IGNORECASE,
)


def _days_written(plain: str, years: set[int]) -> list[touching_words.Day]:
    """Every day a text writes with its month, in order; a range's two ends are two days."""
    out: list[touching_words.Day] = []
    for m in _DATE_RE.finditer(plain):
        month = _MONTHS[m.group(1).lower()]
        y_end = int(m.group(6)) if m.group(6) else None
        y = int(m.group(3)) if m.group(3) else y_end
        first_end = m.end(3) if m.group(3) else m.end(2)
        if m.group(5) is None or _NOT_THAT_DAY_RE.match(plain, m.end()):
            out.append(touching_words.Day(m.start(), first_end, month, int(m.group(2)), y))
            continue
        month_2 = _MONTHS[m.group(4).lower()] if m.group(4) else month
        at = m.start(4) if m.group(4) else m.start(5)
        out.append(touching_words.Day(m.start(), first_end, month, int(m.group(2)), y))
        out.append(touching_words.Day(at, m.end(), month_2, int(m.group(5)), y_end or y))
    for m in _NUM_DATE_RE.finditer(plain):
        month, day, year = (int(x) for x in m.groups())
        out.append(touching_words.Day(m.start(), m.end(), month, day, year))
    return sorted(out, key=lambda d: d.start)


def _more_days_after(plain: str, day: touching_words.Day) -> bool:
    """Whether day numbers with no month follow a day: "March 18 & 22", "March 18, 2026 or the
    22nd". Never a number of something ("March 18, 2026, 14 messages", "the SECOND PHONE")."""
    m = _MORE_DAYS_RE.match(plain, day.end)
    if m is None or re.match(rf"\s+(?:{_NOT_A_DAY_NOUNS})\b", plain[m.end() :], re.IGNORECASE):
        return False
    # after a written year a comma alone starts the sentence: "March 18, 2026, 14 WhatsApp calls"
    return day.year is None or not re.match(r"\s*,(?!\s*(?:and|or|&|/))", plain[day.end :])


def _set_aside(p: _ProposalOut, near: Iterable[about_a_day.Near]) -> _ProposalOut:
    """The model's item with its range's words as the claim is read (`about_a_day.plain`)."""
    if p.window is None:
        return p
    said = p.window.as_written
    for n in near:
        said = n.set_aside(said)
    return p.model_copy(update={"window": p.window.model_copy(update={"as_written": said})})


def _put_back(p: Proposal, near: Iterable[about_a_day.Near]) -> Proposal:
    """The row with "on or about" back in its time range's words."""
    window = p.params.get("window") if isinstance(p.params, Mapping) else None
    if window is None:
        return p
    return replace(p, params={**p.params, "window": about_a_day.marked(window, near)})


def _with_loose_words(p: Proposal, claim: str) -> Proposal:
    """The row with the claim's words that leave room for its time ("on the night of March 12")
    in its time range's words, where the model copied less (`loose_time.marked`)."""
    window = p.params.get("window") if isinstance(p.params, Mapping) else None
    if window is None or p.template_id not in loose_time.TEMPLATES:
        return p
    marked = loose_time.marked(window, claim)
    return p if marked is window else replace(p, params={**p.params, "window": marked})


def _is_near(p: Proposal) -> bool:
    window = p.params.get("window") if isinstance(p.params, Mapping) else None
    return window is not None and about_a_day.words(window.raw) is not None


def _check_days(
    start: datetime,
    end: datetime,
    as_written: str,
    claim: str,
    years: set[int],
    template_id: str,
    open_start: bool,
    open_end: bool,
) -> None:
    """Hold a range a check tests to the days the claim writes and the words that touch them.

    - Two days are one range only where the claim writes one: "from March 17 to March 24",
      "between March 17 and March 24", never "on March 17 and March 24", whose days between are
      no part of the claim. Days in a row ("on March 18 and 19") are one range for a count or
      an absence.
    - A day joined to another ("March 18 or 22", "March 18 & 22") is never read alone where the
      other would then be left out: for a count or an absence always, for a record when the
      claim leaves the day open.
    - The words touching a day are on a short list that leaves it that day
      (`touching_words.before_a_date`): not "every day but", "the week of", "around".
    """
    flat, words = _flat(_nfc(claim)), _flat(_nfc(as_written.strip()))
    plain = _unquoted(flat)
    days = _days_written(plain, years)

    def on(d: date) -> list[int]:
        return [
            i
            for i, w in enumerate(days)
            if (w.month, w.day) == (d.month, d.day)
            and (w.year == d.year if w.year is not None else d.year in years)
        ]

    spans = []
    at = flat.find(words) if words else -1
    while at >= 0:
        spans.append((at, at + len(words)))
        at = flat.find(words, at + 1)
    inside = [i for i, w in enumerate(days) if any(a < w.end and w.start < b for a, b in spans)]
    two_sided = template_id in TWO_SIDED_TEMPLATES
    if two_sided and any(touching_words.turned_round(plain, w.start) for w in days):
        # "between March 1 and March 31, 2026, except on March 21"
        raise Reject("the claim takes a day out of its range, or names one of several")
    first_day, last_day = start.date(), (end - timedelta(microseconds=1)).date()
    pair: tuple[int, int] | None = None
    if open_start or open_end:
        singles = inside
        if end - start == _DAY and start.time() == time(0, 0) and on(first_day):
            # "on or before March 18" is not March 18 alone
            raise Reject("the claim leaves the range open; one day of it is not the range")
        if len(inside) == 2 and touching_words.one_range(plain, *(days[i] for i in inside)):
            pair = (inside[0], inside[1])  # "from March 10, 2026 until March 12, 2026"
            singles = [pair[0]]
    else:
        whole = start.time() == time(0, 0) and end.time() == time(0, 0)
        near = [timedelta(0)] if whole else [timedelta(0), _DAY, -_DAY]
        firsts = sorted({i for n in near for i in on(first_day + n)})
        lasts = sorted({i for n in near for i in on(last_day + n)})
        singles = [i for i in inside if i in firsts or i in lasts] or firsts or lasts
        if len({(days[i].month, days[i].day) for i in singles}) > 1 or (
            whole and first_day != last_day
        ):
            pairs = [
                (i, j)
                for i in firsts
                for j in lasts
                if i < j
                and (
                    (j == i + 1 and touching_words.one_range(plain, days[i], days[j]))
                    or (
                        two_sided
                        and whole
                        and j - i == (last_day - first_day).days
                        and all(k in on(first_day + (k - i) * _DAY) for k in range(i, j + 1))
                        and touching_words.day_list(plain, days[i : j + 1])
                    )
                )
            ]
            if pairs:
                pair = pairs[0]
                singles = [pair[0]]
            elif first_day != last_day:
                raise Reject("the claim writes separate days, not one range")
    for i in singles:
        if (
            before := touching_words.before_a_date(
                plain,
                days[i].start,
                open_end=open_start or open_end,
                spoken_of=template_id == "weekday_date",
            )
        ) is not None:
            raise Reject(f"code does not read {before!r} before the date")
        if (
            template_id != "weekday_date"
            and (
                other := own_date.another_acts_date(
                    plain,
                    days[i].start,
                    days[pair[1]].end if pair else days[i].end,
                    open_end=open_start or open_end,
                    ranged=pair is not None,
                )
            )
            is not None
        ):
            raise Reject(f"code does not read {other!r} beside the date: it may be another act's")
    for i in [pair[1]] if pair else singles:
        if (after := touching_words.after_a_date(plain, days[i].end)) is not None:
            raise Reject(f"code does not read {after!r} after the date")
        if _more_days_after(plain, days[i]):
            raise Reject("the claim writes another day beside the one read")
    ends = (pair[0], pair[1]) if pair else None
    for i in singles if ends is None else ends:
        for j in (i - 1, i + 1):
            if not 0 <= j < len(days) or (ends is not None and j in ends):
                continue
            if (days[i].month, days[i].day) == (days[j].month, days[j].day):
                continue
            joined = touching_words.joined_day(plain, days[i], days[j])
            if joined is not None and (two_sided or joined in ("or", "nor", "/")):
                raise Reject("the claim writes another day beside the one read")


ABOUT_MINUTES = 8  # "at about 7:58 p.m." is 7:50 to 8:05 (the signed case01 sheet, C09)
# the time is tied to the date right after it: "9 p.m. on March 3", "9 p.m. on Monday, March 3"
_TIED = rf"\s*,?\s*(?:on\s+)?(?:(?P<wd>{_WD_RE}),?\s+)?$"
_AT_TIME_RE = re.compile(
    rf"\b(?:at\s+)?(?P<about>about\s+|approximately\s+|around\s+)?{_clock_re('t')}"
    rf"{_zone_opt('z')}{_TIED}",
    re.IGNORECASE,
)
# "approximately between 9 and 11 p.m.": both ends approximate (`_range_approx`)
_PRE_ABOUT = rf"(?P<pre>\b{_ABOUT_W}\s+)?"
_AT_RANGE_RE = re.compile(_PRE_ABOUT + _RANGE_TIME + _zone_opt("z") + _TIED, re.IGNORECASE)
# How long after the act before it a claim's own act came, right before that act's clock time:
# "about six minutes later, at 9:14 p.m.", "Shortly thereafter, at about 9:14 p.m.", "Later that
# evening, at 9:14 p.m.". A closed list; nothing but a comma may stand before "at".
_LATER_N = (
    r"(?:\d{1,3}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|"
    r"twenty|thirty|forty|forty-five|fifty)"
)
_LATER = (
    r"(?:(?:(?:just|only)\s+)?(?:(?:about|approximately|around|roughly|some|less\s+than|"
    r"under|within)\s+)?"
    rf"(?:(?P<later_n>{_LATER_N})|a\s+few|several|a\s+couple(?:\s+of)?)\s+"
    r"(?P<later_unit>seconds?|minutes?|hours?)\s+later"
    r"|(?:moments|seconds|minutes)\s+later"
    r"|(?:shortly|soon)\s+(?:thereafter|afterwards?)"
    r"|later\s+(?:that|the\s+same)\s+(?P<later_part>day|morning|afternoon|evening|night))"
)
_LATER_AT_RE = re.compile(
    rf"\b{_LATER}\s*,?\s+at\s+(?:(?:about|approximately|around)\s+)?{_clock_re('t')}",
    re.IGNORECASE,
)
# the date first, then its time: "On April 30, 2023, at approximately 11:11 a.m. EDT", also
# with how long after another act it was between them (`_LATER`)
_THEN = r"^\s*,?\s*"
_THEN_LATER = re.sub(r"\?P<\w+>", "?:", _LATER)
_THEN_TIME_RE = re.compile(
    rf"{_THEN}(?:{_THEN_LATER}\s*,?\s+(?=at\s))?(?P<at>at\s+)?"
    rf"(?P<about>(?:about|approximately|around)\s+)?{_clock_re('t')}"
    rf"{_zone_opt('z')}",
    re.IGNORECASE,
)
_THEN_RANGE_RE = re.compile(_THEN + _PRE_ABOUT + _RANGE_TIME + _zone_opt("z"), re.IGNORECASE)


def _range_approx(m: re.Match[str]) -> tuple[bool, bool]:
    """Which ends of a range code read are approximate: both after "between about" (or
    "approximately", "around") and "approximately between", the end alone after "and about"."""
    both = bool(m.group("aab") or m.groupdict().get("pre"))
    return both, both or bool(m.group("bab"))


# a time with no a.m. or p.m. right after the date ("On May 2, 2026, between 9 and 11, ..."),
# not a count ("between 10 and 12 messages")
_THEN_LOOSE_RE = re.compile(
    rf"{_THEN}(?:at|between|from)\s+(?:about\s+|approximately\s+|around\s+)?\d{{1,2}}"
    r"(?:\s*(?:and|to|until|till|through|thru|-|–)\s*\d{1,2})?"
    r"(?:\s*(?:hours|hrs|o'clock))?\s*(?:[,.;]|$)",
    re.IGNORECASE,
)
# every time of day the text writes, so one that no range read is never widened to a day
_ANY_TIME_RE = re.compile(
    rf"{_TIME_RE.pattern}|{_TIME24_RE.pattern}|\b(?:noon|midnight)\b", re.IGNORECASE
)
# a time just before the one read, joined to it: a range code did not read as one
_JOINED_RE = re.compile(r"(?:and|to|until|till|through|thru|-|–)\s*$", re.IGNORECASE)
# a time with no a.m. or p.m. tied to the date ("between 9 and 11 on", "at 21:00 on")
_LOOSE_TIME_RE = re.compile(
    r"\b(?:at|about|around|approximately|between|from|and|to|until|till|through|thru)\s+"
    r"\d{1,2}(?::\d{2})?(?:\s*(?:hours|hrs))?" + _TIED,
    re.IGNORECASE,
)
# a weekday the document writes before the date: "on Friday, January 9"
_WD_LEAD = rf"(?:(?:{_WD_RE}),?\s+)?"
_LEAD_RE = re.compile(rf"\b(?:on|between|from)\s+{_WD_LEAD}$", re.IGNORECASE)
# after a plain date, a zone in brackets, or an abbreviation that is never initials ("ET" or
# "PT" after a date may be a person)
_DATE_ZONE_RE = re.compile(
    rf"\s*,?\s*(?:in\s+)?(?:[(\[](?P<z>{_ZONE_AT})[)\]]|(?P<z2>(?-i:UTC|GMT|AKST|AKDT|[ECMP][SD]T|HST)\b|"
    r"(?:eastern|central|mountain|pacific)(?:\s+(?:standard|daylight))?\s+time\b))",
    re.IGNORECASE,
)
_FROM_RE = re.compile(rf"\b(?:between|from)\s+{_WD_LEAD}$", re.IGNORECASE)
# One range of days written with a comma after the year, or a weekday on its last day, which
# `_DATE_RE` reads as two dates: "from March 10, 2026, through March 14, 2026", "between Tuesday,
# March 10, 2026 and Saturday, March 14, 2026" (find W30)
_FULL_DAY = rf"(?:(?:{_WD_RE}),?\s+)?(?:{_MONTH_RE})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?!:)"
_DAYS_THROUGH_RE = re.compile(
    rf"(?:\bbetween\s+(?={_FULL_DAY}(?:,?\s+\d{{4}}\b)?\s*,?\s*and\b)|(?:\bfrom\s+|\bon\s+)?"
    rf"(?={_FULL_DAY}(?:,?\s+\d{{4}}\b)?\s*,?\s*(?:to|through|thru|until)\b))"
    rf"(?P<first>{_FULL_DAY}(?:,?\s+(?P<y1>\d{{4}})\b)?)\s*,?\s*(?P<join>to|through|thru|until|and)"
    rf"\s+(?P<last>{_FULL_DAY},?\s+(?P<y2>\d{{4}})\b)",
    re.IGNORECASE,
)
# a word right before the range read that leaves one end open or names a second end: "after 9
# p.m. on", "from 9 p.m. on", "starting on", "as of", "starting on Friday,"
_OPEN_LEAD_RE = re.compile(
    r"\b(?:after|before|since|until|till|by|from|between|starting|beginning|commencing|"
    r"as\s+of|prior\s+to|up\s+to|no\s+(?:later|earlier)\s+than)\s+"
    rf"(?:on\s+)?{_WD_LEAD}$",
    re.IGNORECASE,
)
# words right after the range read that leave its end open: "at 9 p.m. onward", "or later"
_OPEN_TAIL_RE = re.compile(
    # the phone's-zone words first do not hide the open end: "at 9 p.m. local time onward"
    # (Codex on #150)
    r"(?:\s*,?\s*\(?(?:local(?:\s+time)?|(?:phone|device)(?:'s)?\s+time)\)?)?"
    r"\s*,?\s*(?:(?:and|or)\s+(?:later|after|afterwards?|thereafter|onwards?|beyond|since|"
    r"before|earlier|prior)|onwards?|forward|thereafter|afterwards?|later)\b",
    re.IGNORECASE,
)
_JOIN_AHEAD_RE = re.compile(r"\s*(?:(?:and|to|until|till|through|thru)\b|[-–])", re.IGNORECASE)
# Words that leave one end of a range open or set by something other than the words' own
# times and dates: "before", "after 10:00 a.m.", "since", "beginning at", "by 9 p.m.", "from
# May 1" with no end. A count or an absence on such a range is read by code (R5's extraction
# edges, fill c's rest of the day), never from the model's choice of edge (`_window`).
_OPEN_WORDS_RE = re.compile(
    r"\b(?:before|prior\s+to|until|till|up\s+to|after|since|onwards?|thereafter|afterwards?|"
    r"forward|later|earlier|starting|beginning|commencing|as\s+of|no\s+(?:later|earlier)\s+than)\b"
    rf"|\bby\s+(?:{_ABOUT_W}\s+)?(?:\d|noon\b|midnight\b|(?:{_MONTH_RE})\b|(?:{_WD_RE})\b)"
    r"|\bfrom\b(?!.*(?:\b(?:to|until|till|through|thru|and)\b|[-–]))",
    re.IGNORECASE | re.DOTALL,
)
# The claim's words right around the model's that make them part of a longer range: an
# "about" or an open word right before them ("at approximately" + "7:58 p.m.", "after" +
# "10:00 a.m.", "between" + "2:06"), a time or date joined to them ("9 p.m. and" + "11 p.m."),
# or right after them, a second end or an open end ("2:06" + " and 2:22 p.m.", " or later").
_CUT_BEFORE_RE = re.compile(
    r"(?:\b(?:about|approximately|around|roughly|nearly|almost|circa|approx\.?|after|before|since|until|"
    r"till|by|from|between|starting|beginning|commencing|as\s+of|prior\s+to|up\s+to|"
    r"no\s+(?:later|earlier)\s+than)"
    r"|(?:\d|\b[ap]\.?m\.?|\bnoon|\bmidnight)\s*,?\s*(?:and|or|to|until|till|through|thru|-|–))"
    r"\s*,?\s*(?:(?:at|on)\s+)?$",
    re.IGNORECASE,
)
_CUT_AFTER_RE = re.compile(
    r"^\s*,?\s*(?:(?:and|or|to|until|till|through|thru)\s+(?:(?:at|on)\s+)?"
    rf"(?:{_ABOUT_W}\s+)?(?:\d|noon\b|midnight\b|(?:{_MONTH_RE})\b\.?\s*\d)|[-–]\s*\d|or\s+so\b)",
    re.IGNORECASE,
)


# Words that make what follows the time of another act the claim names, not of its records:
# "arranged by text to meet at 7 p.m. on Thursday, October 30", "planned for May 9", "a
# meeting on June 2". Up to six words may sit between the cue and "for", "at" or "on", none
# across a comma or a stop.
_OTHER_ACT_BEFORE_RE = re.compile(
    r"\b(?:meet|meeting|arranged|planned|scheduled|set|agreed)\b"
    r"(?:\s+[^\s,.;:]+){0,6}?\s+(?:for|at|on)\s*$",
    re.IGNORECASE,
)
# For an event, only words that make the time a plan: "agreed to meet at 7 p.m." states no
# meeting that happened, while "attended a meeting on June 2" states the meeting's own time.
_PLANNED_ACT_BEFORE_RE = re.compile(
    r"\b(?:(?:to|would|will)\s+meet|arranged|planned|scheduled|set|agreed)\b"
    r"(?:\s+[^\s,.;:]+){0,6}?\s+(?:for|at|on)\s*$",
    re.IGNORECASE,
)


# The templates whose range is never the time of another act the claim names.
_OTHER_ACT_TEMPLATES = ("record_time", "message_count", "no_contact", "event")


def time_of_another_act(as_written: str, claim: str, *, planned_only: bool = False) -> bool:
    """True when the model's words, wherever the claim writes them outside quoted words, follow
    a cue that makes them the time of another act ("to meet at 7 p.m. on Thursday, October 30,
    2025"): the time a meeting was set for is not when the messages that set it were sent.
    `planned_only` (for an event) takes only the cues of a plan, never a plain "meeting on"."""
    words = _flat(_nfc(as_written.strip()))
    plain = _unquoted(_flat(_nfc(claim)))
    cue = _PLANNED_ACT_BEFORE_RE if planned_only else _OTHER_ACT_BEFORE_RE
    # Code's own stated range keeps its lead word ("at 7 p.m. on ..."), which is then the
    # cue's last word.
    lead = re.match(r"(?:for|at|on)\b", words, re.IGNORECASE)
    tail = lead.group(0) if lead else ""
    i = plain.find(words) if words else -1
    while i >= 0:
        if cue.search(plain[:i] + tail):
            return True
        i = plain.find(words, i + 1)
    return False


def cut_from_longer(as_written: str, claim: str) -> bool:
    """True when the model's words, wherever the claim writes them, are cut from a longer range
    the claim writes (`_CUT_BEFORE_RE`, `_CUT_AFTER_RE`, `_OPEN_TAIL_RE`, read outside quoted
    words), or lie inside quoted words: code's reading of the words alone would then not be
    the claim's range."""
    words = _flat(_nfc(as_written.strip()))
    text = _flat(_nfc(claim))
    plain = _unquoted(text)
    quotes = [m.span() for m in _QUOTE_SPAN_RE.finditer(text)]
    i = text.find(words) if words else -1
    if i < 0:
        return True
    while i >= 0:
        j = i + len(words)
        if any(a <= i and j <= b for a, b in quotes):
            return True  # "meet me at 9 p.m. on May 9": the message's time, not the claim's
        if any(a < j and i < b and not (i <= a and b <= j) for a, b in quotes):
            # 'March 11, 2026".' copied from '"see you March 11, 2026".': words that cross a
            # quote's edge are part the message's, so masking them alone cannot see the quote
            # (CodeRabbit on #265)
            return True
        rest = plain[j:]
        if (
            _CUT_BEFORE_RE.search(plain[:i])
            or _CUT_AFTER_RE.match(rest)
            or _OPEN_TAIL_RE.match(rest)
        ):
            return True
        i = text.find(words, i + 1)
    return False


@dataclass(frozen=True)
class StatedWindow:
    """A plain range the claim states in its own words: wall clock, end exclusive. `zone` is
    the zone the words give the time in ("EDT"), or None when they give none."""

    raw: str
    start: datetime
    end: datetime
    zone: str | None = None
    # The wall-clock times the words state, when an approximate end widens past them: each
    # must be one instant in the zone too, so "between about 2:05 and 2:55 a.m." on the night
    # the clocks skip that hour is refused although its ends exist (`_zoned_window`).
    stated: tuple[datetime, ...] = ()


# Words that narrow a stated day to a part of it ("the early hours of", "the evening of"),
# which stated_windows does not read: a date written with one is not read as the whole day.
_PART_OF_DAY_RE = re.compile(
    r"\b(?:early|late|mid|wee)\b|\b(?:mornings?|afternoons?|evenings?|nights?|nighttime|"
    r"overnight|dawn|dusk|daybreak|sunrise|sunset|midday|lunchtime|noontime|bedtime)\b|"
    r"\b(?:end|start|beginning|close|middle) of\b|"
    r"\bsmall hours\b|\bfirst thing\b|\bafter (?:dark|work|school)\b",
    re.IGNORECASE,
)


# The year of a date the claim writes: "December 31, 9999", "in March 0001", "12/31/9999".
_DATED_YEAR_RE = re.compile(
    rf"\b(?:{_MONTH_RE})\b\.?(?:\s+\d{{1,2}}(?:st|nd|rd|th)?)?\s*,?\s+(?:of\s+)?(\d{{4}})\b"
    r"|\b\d{1,2}[/-]\d{1,2}[/-](\d{4})\b|\b(\d{4})-\d{2}-\d{2}\b|\b(?:in|year)\s+(0\d{3}|99\d\d)\b",
    re.IGNORECASE,
)


def no_such_year(year: int) -> bool:
    """A year no phone records and whose days code cannot count past: 9999 has no next year."""
    return not 100 <= year <= 9900


def unread_year(text: str) -> str | None:
    """Why a date the claim writes outside quoted words is not read, or None."""
    for m in _DATED_YEAR_RE.finditer(_unquoted(_flat(_nfc(text)))):
        year = next(g for g in m.groups() if g)
        if no_such_year(int(year)):
            return f"the year {year}; not read"
    return None


def _days_through(m: re.Match[str]) -> tuple[datetime, datetime] | None:
    """The first day through the last of a range `_DATE_RE` alone reads as two dates, or None when
    it reads it as one ("from March 10, 2026 through March 14, 2026")."""
    one = _DATE_RE.search(m.group(0))
    if one is None or one.group(5):
        return None
    a, b = _DATE_RE.search(m.group("first")), _DATE_RE.search(m.group("last"))
    if a is None or b is None or unread_year(m.group(0)):
        return None
    y = int(m.group("y2"))
    try:
        first = date(int(m.group("y1") or y), _MONTHS[a.group(1).lower()], int(a.group(2)))
        last = date(y, _MONTHS[b.group(1).lower()], int(b.group(2)))
    except ValueError:
        return None
    if last < first:
        return None
    return datetime.combine(first, time()), datetime.combine(last + _DAY, time())


def stated_windows(text: str, context: str = "") -> list[StatedWindow] | None:
    """Every date the text states, as the range it plainly means, or None when any date is
    not plain: an open range ("before", "after", "since", "until", "from 9 p.m. on", "at 9
    p.m. onward", "or later"), a date with no year in the text or its context, or a time code
    cannot pin to one date.

    - "March 12, 2026": the whole day.
    - "March 20 and March 23, 2026" or "March 10 through March 31, 2026": first day to the
      end of the last.
    - "2:31 a.m. on March 5, 2026" or "On March 5, 2026, at 2:31 a.m.": that minute.
      "about 7:58 p.m." (or "approximately", "around") is 8 minutes either side. "noon" is
      12:00. "midnight" is not read: it may be the start or the end of the day.
    - "Between 9 and 11 p.m. on May 2, 2026", "From 9 p.m. to 11 p.m. ..." or "On May 2, 2026,
      between 9 and 11 p.m.": 9:00 p.m. through the 11:00 p.m. minute. A bare first hour takes
      the end's a.m. or p.m.; a range whose stated times would cross midnight is not read.
      An approximate end is 8 minutes wider, as "about" one time is: "between approximately
      2:06 and 2:22 p.m." (or "approximately between ...") is 1:58 through 2:29 p.m., and
      "between 2:06 and about 2:22 p.m." is 2:06 through 2:29 p.m. That is the words' own
      reading under the signed "about" rule, so it is no wider than the claim for an event
      and no narrower for a count or an absence.
    - A zone written right after the time ("11:11 a.m. EDT", "(ET)", "Eastern Time") is kept
      in `zone`, for the filler to check against the phone's zone.
    - Any time of day the text writes outside quoted words that no range above read (a
      second time, "beginning at", "after 10 a.m.") makes the whole answer None: a time is
      never widened to the whole day. So does a part of the day written beside a whole-day
      date ("in the early hours of", "on the evening of", "late on"): the whole day would
      let any time that day pass.
    """
    years = _stated_years(text, context)
    out: list[StatedWindow] = []
    read: list[tuple[int, int]] = []  # the spans of `plain` the ranges were read from
    plain = _unquoted(text)  # a date or time in quoted words is the message's, not the claim's
    if weekday_mismatch(plain, years):
        return None  # a weekday that is not the date's: never pick one
    if unread_zone(plain) is not None:
        return None  # "9 p.m. pdt", "9 p.m. BST": never read in the phone's zone instead
    whole: list[tuple[int, int]] = []  # the spans of a range of days read as one
    for r in _DAYS_THROUGH_RE.finditer(plain):
        days = _days_through(r)
        if days is None:
            continue
        if _OPEN_LEAD_RE.search(plain[: r.start()]) or _OPEN_TAIL_RE.match(plain[r.end() :]):
            return None
        if _PART_OF_DAY_RE.search(plain) or _THEN_LOOSE_RE.match(plain[r.end() :]):
            return None
        whole.append(r.span())
        read.append(r.span())
        out.append(StatedWindow(text[r.start() : r.end()].strip(), *days))
    for m in _DATE_RE.finditer(plain):
        if any(a <= m.start() and m.end() <= b for a, b in whole):
            continue
        before = plain[max(0, m.start() - 64) : m.start()]
        if any(_has_word(before[-12:], w) for w in (*OPEN_START, *OPEN_END)):
            return None
        y_end = int(m.group(6)) if m.group(6) else None
        y1 = int(m.group(3)) if m.group(3) else y_end
        if y1 is None:
            if len(years) != 1:
                return None
            (y1,) = years
        if no_such_year(y1) or no_such_year(y_end or y1):
            return None  # "December 31, 9999": there is no day after it
        try:
            d1 = date(y1, _MONTHS[m.group(1).lower()], int(m.group(2)))
            if m.group(5):
                mon2 = _MONTHS[m.group(4).lower()] if m.group(4) else d1.month
                d2 = date(y_end or y1, mon2, int(m.group(5)))
            else:
                d2 = d1
        except ValueError:
            return None
        if d2 < d1:
            return None
        start_i, end_i = m.start(), m.end()
        after = plain[m.end() : m.end() + 96]
        rng = _AT_RANGE_RE.search(before)
        at = _AT_TIME_RE.search(before) if rng is None else None
        then: re.Match[str] | None = None
        if rng is None and at is None:
            rng = then = _THEN_RANGE_RE.match(after)
            if rng is None:
                at = then = _THEN_TIME_RE.match(after)
                if at is not None and not (at.group("at") or at.group("about")):
                    at = then = None  # "On May 2, 2026, 9 p.m." ties nothing
        if (rng is not None or at is not None) and m.group(5):
            return None  # a time of day on a range of dates: leave it to the model
        tied = rng or at
        if tied is not None and then is None and tied.group("wd"):
            if _WEEKDAYS.index(tied.group("wd").lower()) != d1.weekday():
                return None  # the weekday does not match the date: never pick one
        if then is not None:
            end_i = m.end() + then.end()
            if (
                _JOINED_RE.search(before)
                or _FROM_RE.search(before)
                or _JOIN_AHEAD_RE.match(plain[end_i:])
            ):
                return None  # "between March 20 at 9 p.m. and March 21 at 1 a.m.": not read
            lead = _LEAD_RE.search(before)
            if lead is not None:
                start_i = m.start() - len(before) + lead.start()
        elif tied is not None:
            start_i = m.start() - len(before) + tied.start()
        stated: tuple[datetime, ...] = ()
        if rng is not None:
            times = _time_range(rng)
            if times is None:
                return None
            # "between approximately 2:06 and 2:22 p.m." is 1:58 to 2:30 p.m.: each
            # approximate end is 8 minutes wider, as "about 2:06 p.m." is; an exact end is its
            # own minute.
            about_start, about_end = _range_approx(rng)
            stated = (datetime.combine(d1, times[0]), datetime.combine(d1, times[1]))
            start = stated[0] - timedelta(minutes=ABOUT_MINUTES if about_start else 0)
            end = stated[1] + timedelta(minutes=ABOUT_MINUTES if about_end else 1)
        elif at is not None:
            if then is None and _JOINED_RE.search(before[: at.start()]):
                return None  # "about 9 p.m. and 11 p.m. on ...": a range not read as one
            tt = _clock(at.group("th"), at.group("tm"), at.group("tap"), at.group("tw"))
            if tt is None:
                return None
            t = datetime.combine(d1, tt)
            stated = (t,)
            if at.group("about"):
                start, end = (
                    t - timedelta(minutes=ABOUT_MINUTES),
                    t + timedelta(minutes=ABOUT_MINUTES),
                )
            else:
                start, end = t, t + timedelta(minutes=1)
        else:
            if _LOOSE_TIME_RE.search(before) or _THEN_LOOSE_RE.match(after):
                return None  # a time code cannot read: never widen it to the whole day
            if _PART_OF_DAY_RE.search(plain):
                # "In the early hours of November 2, 2025", "on the evening of May 7": a part
                # of the day code does not read is never widened to the whole day, where any
                # time that day would pass the check.
                return None
            lead = _LEAD_RE.search(before)
            if lead is not None:
                start_i = m.start() - len(before) + lead.start()
            start = datetime.combine(d1, time(0, 0))
            end = datetime.combine(d2 + timedelta(days=1), time(0, 0))
        zone = tied.group("z") if tied is not None else None
        if zone is None and then is None:  # right after the date: "on March 3, 2026 (UTC)"
            zm = _DATE_ZONE_RE.match(plain[end_i:])
            if zm is not None:
                zone, end_i = zm.group("z") or zm.group("z2"), end_i + zm.end()
        if _OPEN_LEAD_RE.search(plain[:start_i]) or _OPEN_TAIL_RE.match(plain[end_i:]):
            return None  # "after 9 p.m. on ...", "at 9 p.m. onward": an open range, not read
        if rng is None and not m.group(5) and _FROM_RE.search(before):
            return None  # "from January 9, 2026" with no end: not read
        read.append((start_i, end_i))
        out.append(StatedWindow(text[start_i:end_i].strip(), start, end, zone, stated))
    if _NUM_DATE_RE.search(text):
        return None  # numeric dates (3/12/2026) may be either order; never guess
    for t in _ANY_TIME_RE.finditer(plain):
        if not any(a <= t.start() and t.end() <= b for a, b in read):
            return None  # a time no range was read from: never widen it to the whole day
    return out


# Words that leave a range for no contact open to the extraction's edge (validation R5).
_OPEN_RANGE_RE = re.compile(r"\b(?:never|before|prior\s+to|until|after|since)\b", re.IGNORECASE)
# An open range's edges come from the data, so the source spans it by construction; the
# words say what that leaves unseen.
_EDGE_NOTE = "; the edges are the extraction's own, so contact outside its records is not seen"
_HANDLE_RE = re.compile(r"@[\w.-]*\w|\S+@\S*\w")
# Someone the message went to: "REYES received a Telegram message reading ...", "a message
# to REYES" (Codex on #169).
_RECEIVED_AFTER_RE = re.compile(
    r"\s+(?:(?:had|has|have|was|were)\s+)?(?:received|receives|got|gets|was\s+sent)\b",
    re.IGNORECASE,
)
_TO_BEFORE_RE = re.compile(r"\b(?:to|for|toward|towards)\s+$", re.IGNORECASE)
# Any other word for when, outside an open range's one date: a year, a month, a weekday, a
# part of a day or a span ("During 2025 ... never", "never on Mondays"; Codex on #169).
_OTHER_TIME_RE = re.compile(
    rf"\b(?:{_MONTH_RE}|{_WD_RE})s?\b|\b(?:during|within|throughout|"
    r"while|when|whenever|once|again|anymore|weekends?|weekdays?|weeks?|months?|years?|days?|"
    r"nights?|mornings?|afternoons?|evenings?|tonight|today|yesterday|tomorrow|period|"
    r"summer|winter|spring|autumn|holidays?|hours?|minutes?)\b",
    re.IGNORECASE,
)
# One call among those counted: "including a call at 9:00 p.m.", "the last one at" (Codex on
# #169). "Between 1:55 and 2:01 p.m. ... five calls" dates the count itself.
_ONE_CALL_RE = re.compile(
    r"\b(?:including|included|includes|among|of\s+which|one\s+of)\b|"
    r"\b(?:first|last|final|second|third|latest|earliest)\s+of\b|\b(?:a|an|one|the|first|"
    r"last|final|second|third|each|another|latest|earliest)\s+(?:[\w-]+\s+){0,2}(?:call|one)\b",
    re.IGNORECASE,
)
# One call's clause in the plain forms whose two sides code reads from the claim's words, with
# each side a party token (`_party_tokens`): "<A> placed (or made) a call to <B>", "<A> called
# <B>", "<A> received a call from <B>", "<A> missed a call from <B>", and "<A> had N calls with
# <B>", which names no caller. "<A> placed a call from <PHONE> to <B>" names the phone A used,
# read only when A is that phone's exact owner (`call_form`). Nothing else may sit in the
# clause: a word the forms do not hold ("returned", "attempted", "answered", "connected",
# "back") leaves the caller unread, though "answered" and "connected" are read in a stated
# length after it ("that was answered and lasted ...", `_CALL_LENGTH_TAIL_RE`).
_TOKEN = "\x01\x03*\x02"
_CALL_FORM_RE = re.compile(
    rf"^(?P<lead>[^\x01]*?)(?:the\s+)?(?P<a>{_TOKEN})\s+(?:"
    rf"(?P<placed>placed|made)\s+(?P<np_to>[a-z][\w\s-]*?)\s+call"
    rf"(?:\s+from\s+(?:the\s+)?(?P<via>{_TOKEN}))?\s+to"
    rf"|(?P<got>received|missed)\s+(?P<np_from>[a-z][\w\s-]*?)\s+call\s+from"
    rf"|(?P<called>called)"
    rf"|(?P<had>had)\s+(?P<np_with>[\w\s-]*?)\s*\bcalls?\s+with"
    rf")\s+(?:the\s+)?(?:(?P<desc>[A-Za-z][\w-]*(?:\s+[A-Za-z][\w-]*)*?)\s+(?:user|account)\s+)?"
    rf"(?P<shown>(?:party|contact|caller|number|user|account)\s+(?:displayed|shown)\s+as\s+)?"
    rf"(?P<b>{_TOKEN})(?P<tail>[^\x01]*(?:{_TOKEN}[^\x01]*)?)$",
    re.IGNORECASE,
)
# A label before a written identifier, taken off only where something parts it from the
# identifier: "ID 42", "id: 42" and "username lena" are 42 and lena, but "id42" and "idris_m"
# are written so (CodeRabbit on #263). It takes off every label `_ID_LABEL` reads ("user ID
# number 42"; Claude review on #263) and a few more; a label the id tail does not read leaves
# the clause unread, so no caller is made.
_WRITTEN_ID_LABEL_RE = re.compile(
    r"(?i)^(?:(?:user\s*id|account\s*id|user\s*name|id|number)(?:\s+number)?(?:\s*[:#]\s*|\s+)"
    r"|no\.\s*)"
)
_ID_LABEL = r"(?:user\s+id|account\s+id|user\s*name|id)\s*(?:number\s+)?:?\s*"
# The other side's id set beside its name, right after the clause: '"Marc R.," user ID
# 4984911', "(account ID 4984911)", or with no label when the id is itself a party token:
# '"ThisIs DfirTwo," live:.cid.5638f9306b7b8594'. The id never adds a party: the caller is
# read only when the name and the id are one account (`CallForm.one_account`). It does not
# pick between accounts: a name that two accounts carry is refused before the id is read.
_CALL_ID_TAIL_RE = re.compile(
    rf"^\s*,?\s*(?P<open>\()?\s*(?:{_ID_LABEL})?"
    rf"(?P<tok>{_TOKEN})\s*(?(open)\))",  # a bracket is read only when it closes
    re.IGNORECASE,
)
# What a call's noun phrase may hold besides the app's name: one article or ordinal, the
# direction word its verb allows, and a word for a phone call.
_CALL_ARTICLES = frozenset({"a", "an", "another"})
# An ordinal after the article: "placed a second Signal call to". Who placed this call is still
# read; the earlier call the ordinal states is not, so its word keeps the expert-only event
# (`unread_words`, `_UNPLAIN_PHRASES_RE`) and the claim never rests on the checks alone.
_CALL_ORDINALS = frozenset({"first", "second", "third", "fourth", "fifth"})
_CALL_PHONE_WORDS = frozenset({"telephone", "phone", "cellular", "cell"})
# The app a call was on, right after the clause: "called X on Telegram", "via WhatsApp". Only
# the call's own app is taken (`_names_app`); any other words leave the tail as it was.
_CALL_APP_TAIL_RE = re.compile(
    r"^\s*,?\s*(?:on|via|over|using|through)\s+(?:the\s+)?(?P<app>[A-Za-z][\w\s-]*?)(?:\s+app)?"
    r"(?=\s*(?:,|\.|$|that\s+(?:(?:was\s+)?(?:answered|connected)\s+and\s+)?lasted|lasting|for\s))",
    re.IGNORECASE,
)
# A stated length after the clause: "that lasted about two minutes", "lasting 40 seconds".
# "that was answered and lasted ...", "that connected and lasted ...": a call with a stated
# length, which the time row tests, was answered (`_GATED_WORDS`, "length").
_CALL_LENGTH_TAIL_RE = re.compile(
    r"^\s*,?\s*(?:that\s+(?:(?:was\s+)?(?:answered|connected)\s+and\s+)?lasted|lasting|for)"
    r"\s+(?P<len>.+?)\s*\.?\s*$",
    re.I,
)


@dataclass(frozen=True)
class CallForm:
    """A call's clause read by `LocalAssumptionFiller.call_form`: its two sides as party
    tokens, which of them placed the call ('a', 'b' or None for "had calls with"), whether the
    claim says the call was missed, and the length words after it, if any."""

    a: tuple[str, str]  # (kind, value): ("phone", device), ("person", id) or ("acct", words)
    b: tuple[str, str]
    caller: str | None
    missed: bool
    length: str | None
    one_account: bool = False  # the clause names b by a name and its id: one account
    from_phone: str | None = None  # "placed a call from <PHONE> to": the phone a used
    # the clause states a part no check reads, which keeps the claim's expert-only event:
    # "placed a second call" (an earlier call), "the contact displayed as" (a saved contact)
    unread: bool = False


# The words a no-contact claim code fills its sides for may use, beside the phone, the party,
# the range's date and the case's app names (Codex on #169).
_PLAIN_CONTACT_WORDS = frozenset(
    "there was were is has have had did does do not no never any ever at all contact contacts "
    "communication communications communicated communicate communicating between and with the "
    "a an on by via over using through telephone phone number before after since until prior "
    "to or of from app".split()
)
# The words of a call log in a call-only absence ("has no call history with", "logged no
# calls with", "shows no calls with"): plain only when the claim's one kind is calls.
_CALL_LOG_WORDS = frozenset(
    "call calls history log logged logs record records recorded shows in during".split()
)
# One way only: "never sent anything to REYES", "never received anything from" (Codex on #169).
_ONE_DIRECTION_RE = re.compile(
    r"\b(?:sent|sends|sending|send|received|receives|receiving|receive|got|gets|heard|"
    r"contacted|contacts|contacting|reached|incoming|outgoing|inbound|outbound|forwarded)\b",
    re.IGNORECASE,
)
# Another act on a quoted message, which the stated date may date instead of its sending:
# "On March 16, REYES deleted the Telegram message ..." (Codex on #169).
_OTHER_ACT_RE = re.compile(
    r"\b(?:deleted|deletes|deleting|forwarded|forwards|forwarding|read|viewed|opened|saved|"
    r"edited|copied|shared|archived|starred|pinned|screenshotted|replied|responded|reacted|"
    r"answered|answering|answers|"
    r"recovered|found|located|retrieved|extracted|reviewed|discovered|refers|referred|"
    r"referring|refer)\b",
    re.IGNORECASE,
)
# One act timed from another: "about six minutes later", "an hour earlier", "afterward",
# "within a minute of receiving it". The one time the claim states is then another act's, or
# an edge code does not widen, so no range is read from it.
_RELATIVE_TIME_RE = re.compile(
    r"\b(?:later|earlier|afterwards?|thereafter|beforehand)\b|"
    r"\bwithin\s+(?:an?|one|\w+)\s+(?:seconds?|minutes?|hours?|days?)\s+(?:of|after|before)\b",
    re.IGNORECASE,
)
# a word that may start another act before "six minutes later, at": the act the later one is
# counted from ("PETROV texted REYES and six minutes later, at 9:14 p.m., called")
_JOINS_AN_ACT_RE = re.compile(
    r"[;:.](?=\s)|\b(?:and|but|or|then|while|when|as|after|before|until|since|once|who|which|"
    r"that|whom|whose|having|where)\b",
    re.IGNORECASE,
)

# a second act that no such word starts ("PETROV called REYES for five minutes, calling again
# about 30 minutes later, at 11:00 a.m."): the clock time is that act's
_ANOTHER_ACT_RE = re.compile(
    r"\b(?:again|another|second|next|follow\w*|(?!during\b|morning\b|evening\b|lasting\b)\w{3,}ing)\b",
    re.IGNORECASE,
)


def _times_one_act_from_another(text: str) -> bool:
    """Whether the claim's one stated time may be another act's: it times an act from another
    (`_RELATIVE_TIME_RE`), unless the words are one of a closed list set right before the
    claim's only clock time ("About six minutes later, at 9:14 p.m., PETROV called REYES").
    There "at" gives the later act its own time. It is read only when the words open the claim,
    alone or beside its date, or follow one plain act ("PETROV called REYES about six minutes
    later, at 9:14 p.m."), and only with the claim's own date: a date the paragraph gives is
    the earlier act's. A clock time so early that the earlier act may lie on the day before
    keeps the refusal, since the date may be that act's ("On March 12, 2026, 20 minutes later,
    at 12:05 a.m."). How long after what stays a part no check reads (`unread_words`)."""
    bare = _unquoted(_flat(_nfc(text)))
    said = list(_RELATIVE_TIME_RE.finditer(bare))
    if not said:
        return False
    m = _LATER_AT_RE.search(bare)
    if m is None or len(said) != 1 or not m.start() <= said[0].start() < m.end():
        return True
    if len(list(_ANY_TIME_RE.finditer(bare))) != 1 or len(date_mentions(bare)) != 1:
        return True
    if all(d.year is None for d in date_mentions(bare)) or _SEQUENCE_RE.search(bare):
        return True
    lead = _LEAD_DATE_RE.sub(" ", bare[: m.start()])
    if not _LEAD_REST_RE.fullmatch(lead) and (
        any(_JOINS_AN_ACT_RE.search(x) for x in (lead, bare[m.end() :]))
        or "," in lead.strip(" ,")
        or _ANOTHER_ACT_RE.search(lead)
    ):
        return True
    t = _clock(m.group("th"), m.group("tm"), m.group("tap"), m.group("tw"))
    if t is None:
        return True
    part = (m.group("later_part") or "").lower()
    if part:
        # "later that night, at 12:05 a.m." is the next day's
        return t.hour < 6 or (t.hour < 12 and part not in ("morning", "day"))
    unit = (m.group("later_unit") or "").lower()
    n = (m.group("later_n") or "").lower()
    hours = unit.startswith("hour")
    amount = _number(n) if n else None
    if amount is None:
        amount = 12 if hours else 60
    if unit.startswith("second"):
        amount = 5
    gap = timedelta(hours=amount) if hours else timedelta(minutes=amount)
    return timedelta(hours=t.hour, minutes=t.minute) < gap * 1.5 + timedelta(minutes=15)


# Two acts joined in order, one clock time (filler 16, v5 fidelity audit V150): "at
# approximately 3:38 p.m., SUBJECT-3 sent a picture, after which SUBJECT-2 wrote "Got it."".
# The clock time is the first act's; the second has only "after it". A day ("On March 12,
# PETROV replied ..., and then wrote ...") dates both acts, and so does nothing here.
_SEQUENCE_RE = re.compile(
    r"\b(?:after|before|following|upon)\s+(?:which|that|this)\b|\bfollowed\s+by\b|"
    r"\bthen\b|\bsubsequently\b|\bwhereupon\b|\bto\s+which\b|"
    r"\bin\s+(?:response|reply)\b",
    re.IGNORECASE,
)
# A quoted message that is what another act answered (filler 16, V068): 'answered SUBJECT-3's
# question "Are you here yet?" within a minute, at about 3:04 p.m.'. The clock time is the
# answer's, not the quoted question's. The quote is the answered message only right after a
# message's noun or a possessive ("X's question "...", "X's "...""); after anything else it is
# the reply's own words ('replied to the TARGET PHONE by iMessage: "..."', v5 V004 and V008),
# and the clock time is theirs. The words between may hold a title's dot ("Mr."); the quote
# opens with any mark `_QUOTE_SPAN_RE` reads, a straight single mark only where it is no
# possessive.
_QUOTE_OPEN = r"(?:\"|\u201c|\u2018|'(?!s\b))"
_ANSWERED_QUOTE_RE = re.compile(
    r"\b(?:answered|answering|answers|(?:replied|replying|replies|reply|responded|responding|"
    r"responds|response|answer)(?:\s+(?:by|on|via|over|from|in)(?:\s+[\w.-]+){1,3})?\s+to|"
    r"in\s+(?:response|reply)\s+to)\s+"
    r"(?:(?!\b(?:by|via|with|using|over)\b)(?:[^\"\u201c\u201d\u2018\u2019;]|(?<=\w)\u2019(?=\w))){0,80}?"
    r"(?:\b(?:questions?|messages?|texts?|requests?|quer(?:y|ies)|words?)"
    r"(?:\s+(?!(?:with|saying|stating|writing|by|that|and|then)\b)[\w.'\u2019-]+){0,4}"
    r"\s*[,:]?\s*"
    r"|(?:['\u2019]s|s['\u2019])\s+)"
    + _QUOTE_OPEN
    # the quote right after the verb: 'responded to "are you close?"', 'answered "..."' (which
    # may name either side's words); and 'REYES, who had written "..."' (Claude review on #283)
    + r"|\b(?:(?:replied|replying|replies|responded|responding|responds)\s+to|answered|"
    r"answering|answers)\s+"
    + _QUOTE_OPEN
    + r"|\b(?:who|which)\s+had\s+(?:written|sent|asked|texted|said)\b",
    re.IGNORECASE,
)
# 'When REYES asked "are you close?", PETROV answered ...': with a reply verb in the claim, the
# asked quote is the question, and the clock time the answer's.
_ASKED_QUOTE_RE = re.compile(r"\b(?:asked|asking|asks)\s*[,:]?\s*" + _QUOTE_OPEN, re.I)
# "reached" or "reached out to" a person or their phone, never a place ("reached the area near
# the house"); a name is capitalized (Claude review rounds 12 to 17 on #285).
_REACHED = (
    r"reached(?=\s+(?:out\s+to\s+)?(?:the\s+)?(?:him\b|them\b|(?:his|her|their)\s+phone\b|"
    r"her(?=\s*(?:[,.;:]|$)|\s+(?:and|at|on|by|via|over|from|then)\b)|(?-i:[A-Z][\w-]*)\b))"
)
# Finite act verbs (`_SECOND_ACT_VERB_RE`), shared with the leading act phrase's guard.
_ACT_VERBS = (
    r"sent|sends|sending|received|receives|receiving|called|calls|calling|placed|posted|"
    r"shared|forwarded|delivered|uploaded|arrived|arrives|came|comes|rang|rings|asked|asks|"
    r"asking|said|says|told|tells|wrote|writes|writing|written|texted|texts|messaged|"
    r"phoned|dialed|dialled|emailed|e-mailed|FaceTimed|iMessaged|DMed|DM['\u2019]d|Snapchatted|"
    r"contacted|pinged|typed|"
    # "got" or "gets" as an act, never the passive helper ('PETROV got sent a message', in any
    # letter case: 'PETROV GOT SENT'; CodeRabbit review on #289)
    r"(?:got|gets)(?!(?:\s+(?:sent|told|rang|written|left|called|texted|messaged|emailed|"
    r"e-mailed|forwarded|delivered|shared|posted|uploaded|asked|added|tagged|notified|pinged|"
    r"contacted|phoned|dialed|dialled|blocked|rung|received|placed|answered|replied|typed|"
    r"FaceTimed|iMessaged|DMed|Snapchatted)\b))|"
    r"left(?=\s+(?:[\w-]+\s+){0,3}?(?:voicemails?|messages?|notes?)\b)|"
    r"(?<=\bto\s)reach"
)
# Words that start a second act (filler 16): a joining word, a "when", "once", "as soon as"
# or "next" clause, or "within a minute". A clock time written before one is the first act's;
# the act after it has no time of its own.
_SECOND_ACT_RE = re.compile(
    _SEQUENCE_RE.pattern
    + r"|\b(?:when|as\s+soon\s+as)\b|(?<!\bat\s)(?<!\bthan\s)\bonce\b"
    + r"|\bnext\b(?!\s+(?:to|day|week|month|morning|afternoon|evening|night|time)\b)"
    # 'Following a call at about 9:10 p.m., PETROV wrote "..."': the time is the call's. Only
    # an act's noun ("the day after the RAID" is no second act), after a determiner, a
    # possessive or a participle, with up to four words before it that are no act verb ("After
    # the 10:05 p.m. call", "After the TARGET PHONE's call"); never the adjective in "sent the
    # following message" (Claude review rounds 9 to 15 on #285).
    + r"|\b(?:following|after|upon|before)\s+(?:talking|speaking|hanging\s+up|chatting|"
    r"receipt\s+of|hearing\s+from|reading|seeing|viewing|opening|calling|texting|messaging|"
    r"phoning|dialing|dialling|emailing|e-mailing|sending|receiving|getting|FaceTiming|DMing)\b"
    + r"|(?<!\bthe\s)\b(?:following|after|upon)\s+(?:(?:(?:receiving|getting|placing|making|"
    r"taking|answering)\s+)?(?:a|an|the|his|her|their|its|my|your|our|another|one|two|three|"
    r"several|some|[\w-]+['\u2019]s)\s+(?:(?!(?:"
    + _ACT_VERBS
    + r"|replied|replies)\b)[\w:.-]+(?:['\u2019]s)?\s+){0,4}?|"
    r"(?:receiving|getting|placing|making|taking|answering)"
    r"\s+)(?:(?:phone\s+)?calls?|messages?|texts?|iMessages?|pictures?|photos?|photographs?|"
    r"images?|videos?|voicemails?|e-?mails?|questions?|requests?|posts?|FaceTimes?|voice\s+"
    r"notes?|Snapchats?|MMS|DMs?|screenshots?|attachments?|files?|links?|conversations?|"
    r"chats?|exchanges?)\b" + r"|\bwithin\s+(?:an?|one|\w+)\s+(?:seconds?|minutes?|hours?)\b",
    re.IGNORECASE,
)
# A clause with its own subject and past verb after "after" or "before" is another act:
# 'at about 4:00 p.m., after SUBJECT-2 requested a ride, the SECOND PHONE received ...',
# '"You there?" at 9:05 a.m., about 17 minutes after SUBJECT-2 left the group' (fidelity
# validation, v5 V025 and Android 13 D063). The subject is a pronoun, a name or a "the"
# phrase: a pronoun, up to four capitalized words ("SUBJECT-2", "the SECOND PHONE", "Mary
# Lee"), or "the" and one word ("the call ended"), so 'after the meeting PETROV wrote'
# is one act; the verb any past form ending in -ed or a common irregular one. "the day after
# the RAID PETROV sent" dates the act; it names no other one. "Shortly after the RAID PETROV
# wrote" and "after Mass PETROV wrote" read the main clause's subject and verb as the clause's,
# so a match is a second act only where `_after_clause_act` finds its clause apart from the
# main one (Claude review on #303).
_AFTER_CLAUSE_RE = re.compile(
    r"\b(?:after|before)\s+"
    r"(?:(?:he|she|they|we|I|you|it)|(?:the\s+)?(?-i:[A-Z][\w'\u2019-]*)"
    r"(?:\s+(?-i:[A-Z][\w'\u2019-]*)){0,3}|the\s+[\w-]+)"
    r"\s+(?:had\s+)?(?:[a-z]+ed|left|sent|got|made|took|"
    r"came|went|spoke|wrote|told|said|saw|met|ran|rang|gave|found|heard|paid|sold|bought|"
    r"brought|drove|rode|hung\s+up|shut|put|set|read|deleted|lost|kept|began|broke|"
    r"threw|stole|hid|fled|sat|stood|woke|slept|ate|drank)\b",
    re.IGNORECASE,
)


def _after_clause_act(flat_claim: str, bare: str, m: re.Match[str]) -> bool:
    """Whether an "after/before X verbed" match (`_AFTER_CLAUSE_RE`) is a clause of its own:
    it trails an act verb the claim already wrote ('wrote "You there?" at 9:05 a.m., about 17
    minutes after SUBJECT-2 left the group', Android 13 D063), or a comma ends it before any
    quote or clock time (', after SUBJECT-2 requested a ride, the SECOND PHONE received',
    v5 V025). Otherwise the matched subject and verb may be the main clause's ('Shortly after
    the RAID PETROV wrote "ok"'), and the claim has one act (Claude review on #303)."""
    if _SECOND_ACT_VERB_RE.search(bare, 0, m.start()):
        return True
    end = _AFTER_CLAUSE_END_RE.match(bare, m.end())
    if end is None:
        return False
    tail = slice(m.end(), end.end())
    if _QUOTE_SPAN_RE.search(flat_claim[tail]) or _ANY_TIME_RE.search(bare[tail]):
        return False
    # the comma must open a main clause with its own act: "..., shortly after the RAID PETROV
    # called REYES, his brother." sets off an appositive, not a clause (Claude review on #303)
    main = _MAIN_AFTER_COMMA_RE.match(bare, end.end())
    rest = bare[end.end() : end.end() + (len(main.group()) if main else 0)]
    return bool(_SECOND_ACT_VERB_RE.search(rest) or _REPLY_VERB_RE.search(rest))


# The words an after-clause runs to (`_after_clause_act`), and the clause after its comma.
_AFTER_CLAUSE_END_RE = re.compile(r"[^,;:.!?]*,")
_MAIN_AFTER_COMMA_RE = re.compile(r"[^,;:!?]*?(?=[,;:!?]|\.(?:\s|$)|$)")


# A clause opener, for a quote inside the clause (`_in_after_clause`): the opener word alone,
# whatever subject and verb follow ("after PETROV quickly texted", "after PETROV's brother
# texted", "by the time PETROV texted"), but not one a clock time follows ("after about 9:10
# p.m."). The gap from it to the quote breaks only at punctuation, never at "and" or "but"
# ("after PETROV and his brother texted"; Claude duet on 670177c and b59223d).
_QUOTE_CLAUSE_OPENER_RE = re.compile(
    r"\b(?:after|before|until|till|since|because|while|whilst|as|once|when|whenever|although"
    r"|though|unless|whereas|upon|by\s+the\s+time|the\s+(?:moment|minute|instant)|prior\s+to)\b"
    r"(?!\s+(?:(?:about|approximately|around|roughly|nearly|just|shortly)\s+)?"
    r"(?:\d{1,2}(?::\d{2}|\s*[ap]\.?\s?m\b)|\d{3,4}\s*(?:hours|hrs)\b|midnight\b|noon\b))",
    re.IGNORECASE,
)
_GAP_MARK_RE = re.compile(r"[,;!?]|(?<!\d):(?!\d)|(?<!\b[ap])(?<!\b[ap]\.m)\.")
_INTRO_PUNCT_RE = re.compile(r"[\s,:;]*$")
_ED_WORD_RE = re.compile(r"\b[a-z]+ed\b", re.IGNORECASE)
# a word a period may abbreviate: a capitalized word of up to four letters ("Mr", "Dr", "St",
# "Capt") or dotted letters ("U.S"); a real sentence end after one is not read (safe side)
_ABBREVIATION_END_RE = re.compile(r"(?<![\w.])(?:[A-Z][A-Za-z]{0,3}|(?:[A-Za-z]\.)+[A-Za-z])$")
# the words right before a clause opener that only say how long before or after ("the day
# after", "two hours before", "shortly after"); they are set aside before the lead is read
_TIME_ONLY_LEAD_RE = re.compile(
    r"(?<![\w-])(?:(?:the|a|an|one|two|three|four|five|six|several|a\s+few|few|\d+)\s+)?"
    r"(?:(?:day|night|morning|afternoon|evening|week|month|year|second|minute|hour|moment)s?"
    r"|shortly|soon|right|just|immediately|long)\s*$",
    re.IGNORECASE,
)


def _gap_ended(
    bare: str,
    opener: re.Match[str],
    quote_start: int,
    names: Collection[str],
    range_words: str,
) -> bool:
    """Whether punctuation between a clause opener (ending at `start`) and a quote really ends
    the clause, failing closed (Claude duet on 9f5f159, #303). The punctuation that introduces
    the quote ('texted REYES: "..."', 'wrote, "..."') never does. A comma, semicolon, colon or
    period does only when the words from it to the quote are the plain main-clause shape and
    no main clause stands before the opener (the sentence's words before it are none, or only
    `_plain_opener_lead`'s): 'At 9:10 p.m., after REYES called him, PETROV wrote "ok"' ends
    it; an appositive ('after PETROV, his brother, texted'), a title ('after the retired Mr.
    PETROV texted') and a mark inside a trailing clause ('went offline since, earlier, PETROV
    wrote') do not (validation overseer run 11 on f203764). A period also needs a verb before it,
    so "Mr." and "Dr." never end it. A "!" or "?" never ends it ("(angry!)", "Yahoo!"), nor
    does a mark that ends a sentence (`_ends_sentence`: the quote then stands in a new sentence,
    which keeps only a time of its own) or a mark after a clock time of the range inside the
    clause, that clause's act's time (Claude duet on 921f953 and d0fc27f). An opener that
    begins its sentence with no verb before the first comma is a
    phrase, not a clause ("After the meeting, at 9:10 p.m., PETROV wrote", "Before long,
    ..."), so that comma ends it, when a clock time of the
    range follows it before the quote: the time is then the main clause's."""
    start = opener.end()
    end = start + _INTRO_PUNCT_RE.search(bare[start:quote_start]).start()
    first = True
    starts = [e.end() for e in _SENTENCE_END_RE.finditer(bare, 0, opener.start())]
    lead = bare[starts[-1] if starts else 0 : opener.start()]
    # no main clause stands before the opener (validation overseer run 11 on f203764)
    if (how_long := _TIME_ONLY_LEAD_RE.search(lead)) is not None:
        lead = lead[: how_long.start()]  # "the day after", "two hours before"
    lead_ok = not lead.strip() or _plain_opener_lead(lead, range_words)
    written = tuple(sorted({n for n in names if n.strip()}, key=lambda n: (-len(n), n)))
    for k in _GAP_MARK_RE.finditer(bare, start, end):
        mark = k.group()
        if mark in "!?" or (mark in ".;" and _ends_sentence(bare, k)):
            # "(angry!)", "Yahoo!": inside the clause. A mark that ends a sentence leaves the
            # quote in a new one, which `_clock_time_of_another_act` times by its own words
            # alone; the opener's lead never times it (Claude duet on d0fc27f).
            continue
        if _range_time_after(bare, start, range_words, k.start()):
            continue  # the range's time stands inside the clause: its act's, never the quote's
        if mark == "." and (
            _ABBREVIATION_END_RE.search(bare, 0, k.start())
            or not (
                _SECOND_ACT_VERB_RE.search(seg := bare[start : k.start()])
                or _SEND_SAY_WORD_RE.search(seg)
                or _ED_WORD_RE.search(seg)
            )
        ):
            continue  # "Mr.", "St.", "U.S.", "J.", or a period before the clause's verb
        if (
            first
            and mark == ","
            and _starts_sentence(bare, opener.start())
            and _range_time_after(bare, k.end(), range_words, end)
        ):
            seg = bare[start : k.start()]
            if not (
                _SECOND_ACT_VERB_RE.search(seg)
                or _SEND_SAY_WORD_RE.search(seg)
                or _ED_WORD_RE.search(seg)
            ):
                return True
        if mark in ",;:":
            first = False
        if not lead_ok:
            continue
        rest = bare[k.end() : end]
        r = _unquoted(_flat(_nfc(range_words))).strip().strip(",")
        if r and (found := re.search(re.escape(r), rest, re.IGNORECASE)) is not None:
            rest = rest[: found.start()] + " " + rest[found.end() :]
        unnamed = rest
        for n in written:
            unnamed = re.sub(rf"(?<![\w-]){re.escape(n)}(?![\w-])", " ", unnamed)
        if (
            _plain_main_clause_re(written).fullmatch(rest)
            and not _MAIN_TIME_WORD_RE.search(rest)
            and not re.search(r"\d", unnamed)
        ):
            return True
    return False


def _ends_sentence(bare: str, mark: re.Match[str]) -> bool:
    """Whether a mark ends a sentence: a ";", or a ".", "!" or "?" `_SENTENCE_END_RE` reads as
    one. "Mr." before a name counts, failing closed: it never joins two sentences' words."""
    return mark.group() == ";" or bool(_SENTENCE_END_RE.match(bare, mark.start()))


def _quote_sentence(bare: str, span: tuple[int, int]) -> tuple[int, int]:
    """The quote's own sentence: from the last sentence end (`_SENTENCE_END_RE`, or a ";")
    before the quote to the next one after it, or the text's ends."""
    ends = [*_SENTENCE_END_RE.finditer(bare), *re.finditer(";", bare)]
    start = max((e.end() for e in ends if e.end() <= span[0]), default=0)
    stop = min((e.start() for e in ends if e.start() >= span[1]), default=len(bare))
    return start, stop


# A joint in a sentence: where a clause before the quote may end (validation overseer family
# GS, 12-20, #303). A phone number's "(919)" and an e-mail's dot are none.
_TIME_ACT_JOINT_RE = re.compile(
    r"[,;:\[\]\u2014\u2013]|\((?!\d{3}\))|(?<!\(\d{3})\)|\s-\s|\.(?=\s|[A-Z])"
    r"|\b(?i:and|but)\b"
)
# A verb of a timed act: any past form in -ed or a common irregular one ("went offline",
# "arrived", "left", "was arrested"), as `_AFTER_CLAUSE_RE` reads them
_TIMED_ACT_VERB_RE = re.compile(
    r"\b(?:[a-z]+ed|left|got|made|took|came|went|spoke|saw|met|ran|rang|gave|found|heard|paid"
    r"|sold|bought|brought|drove|rode|hung\s+up|shut|put|set|deleted|lost|kept|began|broke"
    r"|threw|stole|hid|fled|sat|stood|woke|slept|ate|drank)\b",
    re.IGNORECASE,
)
# The words around a time that change nothing: a zone, "local time", a weekday
_TIME_FRAME_WORD_RE = re.compile(
    rf"\b(?:[ECMP][SD]?T|UTC|GMT|(?:eastern|central|mountain|pacific)"
    rf"(?:\s+(?:standard|daylight))?(?:\s+time)?|local\s+time|{_WD_RE})\b",
    re.IGNORECASE,
)


def _time_has_its_own_act(
    flat: str,
    bare: str,
    start: int,
    span: tuple[int, int],
    range_words: str,
    names: Collection[str] = (),
) -> bool:
    """Whether, in the quote's own sentence, the range's clock time already has an act before
    the quote: words with a verb of a timed act stand between the time and a joint (`,`, `;`,
    `:`, a bracket, a dash, a full stop, "and", "but") before the quote ('At 4:00 p.m. the
    SECOND PHONE went offline, PETROV having texted REYES "sure"', '... went offline and PETROV
    had earlier texted', '... went offline (PETROV texted', '... went offline.PETROV texted';
    validation overseer family GS on 28d245b, #303). Not such words: lead words, dates, zones
    and weekdays; a clause an opener begins ("after REYES called him", read by
    `_in_after_clause`); words with a send or say word (the quote's own act); and a participle
    before an "as" that names a quote ('the account displayed as "Ay Bee," user ID 12, wrote'),
    which names an account, not an act. The plain main-clause shape keeps the time."""
    if _plain_before_quote(bare, span[0], range_words, names):
        return False
    want = {
        _range_time_key(t.group())
        for t in _ANY_TIME_RE.finditer(_unquoted(_flat(_nfc(range_words))))
    }
    intro = start + _INTRO_PUNCT_RE.search(bare[start : span[0]]).start()
    quotes = {q.start() for q in _QUOTE_SPAN_RE.finditer(flat)}

    def blank(m: re.Match[str]) -> str:
        return " " * len(m.group())

    for t in _ANY_TIME_RE.finditer(bare, start, intro):
        if _range_time_key(t.group()) not in want:
            continue
        seg = _LEAD_DATE_RE.sub(blank, bare[t.end() : intro])
        seg = _TIME_FRAME_WORD_RE.sub(blank, _ANY_TIME_RE.sub(blank, seg))
        # a participle before an "as" that names a quote names an account, never an act
        for a in re.finditer(r"(?i)\b[a-z]+ed\s+as\b", seg):
            after = t.end() + a.end()
            if after + len(flat[after:]) - len(flat[after:].lstrip()) in quotes:
                seg = seg[: a.start()] + " " * (a.end() - a.start()) + seg[a.end() :]
        for j in _TIME_ACT_JOINT_RE.finditer(seg):
            words = seg[: j.start()].replace(",", " ").strip()
            lead = _LEAD_REST_RE.match(words)
            words = words[lead.end() if lead else 0 :]
            if (
                words
                and not _QUOTE_CLAUSE_OPENER_RE.match(words)
                and not _SEND_SAY_WORD_RE.search(words)
                and (_SECOND_ACT_VERB_RE.search(words) or _TIMED_ACT_VERB_RE.search(words))
            ):
                return True
    return False


def _starts_sentence(bare: str, at: int) -> bool:
    """Whether only space or opening marks stand between `at` and its sentence's start."""
    before = bare[:at].rstrip(" \t\n\"'\u201c\u2018(")
    return not before or before[-1] in ".!?"


def _in_after_clause(
    flat_claim: str,
    span: tuple[int, int],
    range_words: str = "",
    names: Collection[str] = (),
) -> bool:
    """Whether a quote sits inside a clause a `_QUOTE_CLAUSE_OPENER_RE` word opens ("after",
    "because", "by the time", ...), whatever subject and verb follow it: the quoted message is
    then the clause's act, never the main clause's time. One fail-closed rule for every
    position of the clause (Claude review round 2 and Claude duet on adb47f3, 670177c and
    b59223d on #303). A quote whose opening mark follows such an opener, with no punctuation
    break between them (`_OPENER_GAP_BREAK_RE`; "and" does not break), is the clause's act
    when a comma closes the clause past the quote ('At 4:00 p.m., after REYES wrote "where
    are you", PETROV wrote "here"'), or when words other than the range's own, clock times and
    dates follow the quote to the sentence's end ('after PETROV texted REYES "..." he went
    offline'). Otherwise it is the clause's act unless (a) a clock time of the range stands
    after the quote's closing mark in the same clause ('Two days after the RAID PETROV wrote
    "ok" at 9:10 p.m.'), or (b) the words from the sentence's start to the opener are only the
    range's own words, one plain date and lead words (`_plain_opener_lead`: 'At 9:10 p.m.
    after Mass PETROV wrote "ok"'). A main clause before the opener ('the SECOND PHONE went
    offline two hours after PETROV texted REYES "..."') leaves the quote the clause's act."""
    bare = _unquoted(flat_claim)
    quotes = {q.start() for q in _QUOTE_SPAN_RE.finditer(flat_claim)} - {span[0]}
    for m in _QUOTE_CLAUSE_OPENER_RE.finditer(bare):
        if m.end() > span[0] or _gap_ended(bare, m, span[0], names, range_words):
            continue
        after = m.end() + len(flat_claim[m.end() :]) - len(flat_claim[m.end() :].lstrip())
        if m.group().casefold() == "as" and after in quotes:
            continue  # 'displayed as "Josh Hickman,"': this "as" names a quote, opens no clause
        end = _AFTER_CLAUSE_END_RE.match(bare, m.end())
        if end is not None and span[1] <= end.end():
            return True
        stop = _SENTENCE_END_RE.search(bare, span[1])
        if _words_past_the_time(flat_claim[span[1] : stop.start() if stop else None],
                                range_words):  # fmt: skip
            return True
        if _range_time_after(bare, span[1], range_words):
            continue
        starts = [e.end() for e in _SENTENCE_END_RE.finditer(bare, 0, m.start())]
        if _plain_opener_lead(bare[starts[-1] if starts else 0 : m.start()], range_words):
            continue
        return True
    return False


def _range_time_key(t: str) -> str:
    return re.sub(r"[\s.]", "", t).casefold()


def _plain_opener_lead(lead: str, range_words: str) -> bool:
    """`_plain_lead`, or the same with the range's clock time standing for its words ("At 9:10
    p.m." for "at approximately 9:10 p.m."): only the range's own times, one plain date and
    lead words, and no other clock time."""
    if _plain_lead(lead, range_words):
        return True
    want = {
        _range_time_key(t.group())
        for t in _ANY_TIME_RE.finditer(_unquoted(_flat(_nfc(range_words))))
    }
    times = list(_ANY_TIME_RE.finditer(lead))
    if not times or any(_range_time_key(t.group()) not in want for t in times):
        return False
    rest, dates = _LEAD_DATE_RE.subn(" ", _ANY_TIME_RE.sub(" ", lead))
    return dates <= 1 and bool(_LEAD_REST_RE.fullmatch(rest))


def _range_time_after(bare: str, at: int, range_words: str, stop: int | None = None) -> bool:
    """Whether a clock time of the range stands after `at`, before the clause's next break
    (or before `stop`, when given)."""
    if stop is None:
        brk = _CLAUSE_END_RE.search(bare, at)
        stop = brk.start() if brk else None
    tail = bare[at:stop]
    want = {
        _range_time_key(t.group())
        for t in _ANY_TIME_RE.finditer(_unquoted(_flat(_nfc(range_words))))
    }
    return any(_range_time_key(t.group()) in want for t in _ANY_TIME_RE.finditer(tail))


def _words_past_the_time(tail: str, range_words: str) -> bool:
    """Whether the words after a quote hold more than the range's own words, clock times,
    dates, "at", "on", "about", "around", "approximately" or "roughly", and punctuation."""
    r = _unquoted(_flat(_nfc(range_words))).strip().strip(",")
    if r and (found := re.search(re.escape(r), tail, re.IGNORECASE)) is not None:
        tail = tail[: found.start()] + " " + tail[found.end() :]
    tail = _LEAD_DATE_RE.sub(" ", _ANY_TIME_RE.sub(" ", tail))
    return not _LEAD_REST_RE.fullmatch(re.sub(r"[.!?\u2026\"'\u201d\u2019)\]]", " ", tail))


# A clause that opens with "After", "Following", "Upon", "Before" or "Prior to", before any
# clock time in the claim, times the act it names, unless the words are a bare time ("After 9:10
# p.m., ..."): 'After a conversation with REYES at about 9:10 p.m., PETROV wrote "..."', 'On
# Thursday, March 19, 2026, after calling REYES at 9:10 p.m., ...'. After the clock time ('At
# 9:10 p.m. ..., after the meeting, PETROV wrote') the time is the main clause's (Claude review
# rounds 9, 17 and 18 on #285).
_LEADING_ACT_RE = re.compile(
    r"(?:^|[,;:]\s*|[.!?]\s+)\W*(?:after|following|upon|before|prior\s+to)\s+"
    r"(?!(?:about|approximately|around|roughly|nearly|just|shortly)?\s*(?:\d{1,2}:\d{2}|"
    r"\d{1,2}\s*[ap]\.?\s?m\b|midnight\b|noon\b))"
    r"(?!(?:request|arrival|return|review|instruction|information)\b(?!\s+(?:of|from)\b))"
    r"(?!long\b)",
    re.IGNORECASE,
)
# A leading clause that ends before the clock time ('After the meeting, at 9:10 p.m. on March
# 19, 2026, PETROV wrote', 'Before long, at 9:10 p.m., ...') leaves the time to the main
# clause; a date's comma ('After the call on March 19, 2026, at 9:10 p.m.') does not end it
# (CodeRabbit review on #285). A title's period ('After the meeting with Mr. REYES, at 9:10
# p.m., ...') does not end the clause. The clock time must open the main clause: a name, a
# determiner or a pronoun follows it (after its date, if any), never a verb that ends the
# leading clause ('after REYES, at 9:10 p.m., hung up, PETROV wrote' keeps the leading act).
# A zone after the time ('9:10 p.m. (EDT)') is part of the time; a zone, a weekday or month
# before a comma or a number, or a time phrase ending at a comma ('our time,', 'that night,') never
# opens the main clause ('MAY wrote' and 'the night shift supervisor wrote' do).
_LEADING_CLAUSE_THEN_TIME_RE = re.compile(
    r"(?:[^,;:.!?]|\b(?:Mr|Mrs|Ms|Dr|Sgt|Det|Lt|Capt|Ofc|Jr|Sr|St)\.)*,\s*(?:at\s+)?"
    r"(?:about\s+|approximately\s+|around\s+|roughly\s+)?"
    # the a.m. or p.m. is taken whole, never left for the main clause ('AT 9:10 P.M. OUR TIME')
    r"(?:\d{1,2}:\d{2}(?:\s*[ap]\.?\s?m\b\.?|(?!\s*[ap]\.?\s?m\b))|\d{1,2}\s*[ap]\.?\s?m\b\.?|"
    r"midnight|noon)"
    rf"(?:\s*\(?{_ZONE}\)?)?"
    r"(?:\s+on\s+(?:[A-Za-z]+,\s+)?(?:[A-Za-z]+\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s*\d{4}|"
    r"\d{1,2}/\d{1,2}/\d{2,4}))?"
    r",?\s+"
    # never a zone, a weekday or a month, nor a time phrase ('our time', 'that night', 'the
    # next day'): those still belong to the leading clause
    rf"(?!{_ZONE}|(?:Eastern|Central|Mountain|Pacific)\b|(?:Monday|Tuesday|Wednesday|Thursday|"
    r"Friday|Saturday|Sunday|January|February|March|April|May|June|July|August|September|"
    r"October|November|December)\b\s*[,\d])"
    r"(?P<subj>(?-i:[A-Z])\w*\b|(?:the|a|an|his|her|their|its|my|your|our|this|that|these|those|"
    r"he|she|they|we|I|you|it|someone|somebody|anyone|anybody|everyone|nobody|no\s+one)\b)"
    r"(?!(?:\s+[\w-]+){0,2}?\s+(?:time|night|evening|morning|afternoon|day|week|hour)s?\s*,)",
    re.IGNORECASE,
)
# A reply verb is a second act too, in a claim that quotes a message, when the claim names an
# act or a quote before it: 'a picture arrived on the TARGET PHONE and PETROV replied "..."',
# 'REYES's question "..." was answered by PETROV at 9:04'. A reply with nothing before it
# ('SUBJECT-4 replied to the TARGET PHONE by iMessage: "..."', v5 V004, V008) is one act, and
# the time is its own; so is a call "answered" in a claim that quotes nothing (v5 V060).
_REPLY_VERB_RE = re.compile(
    r"\b(?:replied|replies|replying|responded|responds|responding|answered|answers|answering|"
    r"reacted|reacts|reacting|reply|response|responses|answer)\b|"
    r"\b(?:wrote|writes|texted|texts|messaged|typed)\s+back\b",
    re.IGNORECASE,
)
_ACT_BEFORE_REPLY_RE = re.compile(
    r"\b(?:sent|sends|sending|received|receives|receiving|got|gets|called|calls|calling|placed|"
    r"posted|shared|forwarded|delivered|uploaded|arrived|arrives|came|comes|rang|rings|asked|"
    r"asks|asking|said|says|told|tells|wrote|writes|writing|written|texted|texts|messaged|"
    + _REACHED
    + r"|phoned|dialed|dialled|emailed|"
    r"e-mailed|FaceTimed|iMessaged|DMed|DM['\u2019]d|Snapchatted|contacted|pinged|"
    r"pictures?|photos?|photographs?|images?|videos?|messages?|texts?|questions?|voicemails?|"
    r"files?|emails?|requests?|links?)\b",
    re.IGNORECASE,
)


# An act verb after another act verb, in a claim that quotes a message, starts a second act
# too: 'REYES sent a picture and PETROV wrote "on my way"' (Claude review on #283).
_SECOND_ACT_VERB_RE = re.compile(
    r"\b(?:" + _ACT_VERBS + r")\b|\b" + _REACHED,
    re.IGNORECASE,
)
# A "that" or "which" clause whose verb follows it at once, or after one of these words,
# describes the same act ('a text that said "..."', 'a picture that was sent by REYES'); never
# two words ('that was also forwarded', 'that had been sent'). One with its own subject is
# that subject's act ('told PETROV that SMITH wrote "..."', 'a picture, which PETROV
# forwarded'), and so is a "who" clause on a person ('sent to PETROV, who wrote "..."')
# (Claude review on #283, #285).
# A forward, share, post, upload or delivery is another act even in a "that was" clause ('a
# picture that was forwarded to SMITH') (Claude review round 17 on #285).
_ALWAYS_ANOTHER_ACT = frozenset({"forwarded", "shared", "posted", "uploaded", "delivered"})
_RELATIVE_BEFORE_RE = re.compile(
    r"\b(?:that|which)\s+(?:(?:was|were|is|are|also|just|only|simply)\s+)?$",
    re.IGNORECASE,
)


_CLAUSE_STOP_RE = re.compile(r"[,;:]")
# A main-clause subject that a modifier may follow: one name or a short "the ..." phrase, with
# no preposition in it.
_BARE_SUBJECT_RE = re.compile(
    r"(?!.*\b(?:in|on|at|of|from|near|by|during|for|with)\b)[\w.'\u2019-]+(?:\s+[\w.'\u2019-]+){0,3}\s*",
    re.IGNORECASE,
)
# One modifier between commas after that subject: a participle phrase ('using the TARGET
# PHONE') or an appositive ('the defendant'), up to its closing comma.
_SUBJECT_MODIFIER_RE = re.compile(
    r"\s*(?:[A-Za-z]+ing\b|(?:the|a|an|his|her|their|its)\s)[^,;:.!?\"\u201c]*(?=,)",
    re.IGNORECASE,
)


def _main_clause_after_time(bare: str, pos: int) -> bool:
    """True when the leading clause at `pos` ends at a comma right before a clock time that
    opens the main clause (`_LEADING_CLAUSE_THEN_TIME_RE`), and that main clause's subject is
    followed by its own act verb: 'After the meeting, at 9:10 p.m., PETROV wrote'. A clause
    that goes on past the time ('after REYES, at 9:10 p.m. Tuesday in Chicago, hung up,
    PETROV wrote') still belongs to the leading act (CodeRabbit review on #285)."""
    m = _LEADING_CLAUSE_THEN_TIME_RE.match(bare, pos)
    if m is None:
        return False
    start = m.start("subj")
    stop = _CLAUSE_STOP_RE.search(bare, start)
    end = len(bare) if stop is None else stop.start()
    if _predicate_at(bare, m.end("subj"), end, bare[start : m.end("subj")]):
        return True
    # A bare subject set off by one modifier ('PETROV, using the TARGET PHONE, wrote', 'PETROV,
    # the defendant, wrote') takes its verb right after the modifier's closing comma
    # (CodeRabbit review on #285). A subject with more words ('Tuesday in Chicago, ...') never
    # does.
    if stop is None or stop.group() != "," or not _BARE_SUBJECT_RE.fullmatch(bare, start, end):
        return False
    mod = _SUBJECT_MODIFIER_RE.match(bare, stop.end())
    if mod is None or _MAIN_ACT_VERB_RE.search(bare, mod.start(), mod.end()):
        return False
    after = _CLAUSE_STOP_RE.search(bare, mod.end() + 1)
    return _predicate_at(
        bare, mod.end() + 1, len(bare) if after is None else after.start(), bare[start:end]
    )


# The main clause's own verb: an act verb or a reply verb, never a reply noun ('his reply in
# hand') (CodeRabbit review on #285).
_MAIN_ACT_VERB_RE = re.compile(
    _SECOND_ACT_VERB_RE.pattern + r"|\b(?:replied|responded|answered|reacted|responds|reacts)\b",
    re.IGNORECASE,
)
# A reply verb's -ing form is the main verb only after a helper ('PETROV was replying'); after
# a determiner it is part of a noun ('the answering machine') (CodeRabbit review on #285).
_ING_REPLY_RE = re.compile(r"(?:replying|responding|answering|reacting)\b", re.IGNORECASE)
_HELPERS = frozenset(
    {"was", "were", "is", "are", "am", "be", "been", "being", "kept", "started", "began"}
)
# One word that may stand between the subject and its verb ('the night shift supervisor
# wrote', 'PETROV from Chicago wrote', 'the chief of staff wrote', 'PETROV was replying',
# 'PETROV that night wrote'): at most three, none a joining word or a relative word, so
# 'REYES hung up before PETROV wrote' and 'the man who REYES called wrote' are not the
# subject's own clause (CodeRabbit review on #285).
_GAP_WORD_RE = re.compile(
    r"\s*(?!(?:before|after|and|then|when|while|as|until|once|so|but|or|because|since|"
    r"whereupon|who|whom|whose|which)\b|that\b(?!\s+(?:night|morning|evening|afternoon|day|"
    r"week|time)\b))[\w.'\u2019-]+\s+",
    re.IGNORECASE,
)


def _predicate_at(bare: str, start: int, end: int, subject: str) -> bool:
    """True when the main clause's act or reply verb follows `start` within bare[:end], with
    at most three words before it, none a joining word (`_GAP_WORD_RE`). The subject word
    itself never counts ('AFTER REYES, AT 9:10 P.M., ANSWERED, ...')."""
    pos = start
    words = subject.split()
    for _ in range(4):
        lead = re.compile(r"\s*").match(bare, pos, end)
        at = pos if lead is None else lead.end()
        if _MAIN_ACT_VERB_RE.match(bare, at, end):
            return True
        if _FINITE_REPLY_RE.match(bare, at, end) and not _reply_is_noun(words):
            return True
        if _ING_REPLY_RE.match(bare, at, end) and words and words[-1].lower() in _HELPERS:
            return True
        word = _GAP_WORD_RE.match(bare, pos, end)
        if word is None:
            return False
        words.append(word.group().strip())
        pos = word.end()
    return False


# 'replies' and 'answers' are verbs after a name or a pronoun ('PETROV replies', 'the chief of
# staff replies'), nouns in a phrase that a determiner or a possessive opens ('his replies in
# hand', 'his new replies', "PETROV's answers") (CodeRabbit review on #285).
_FINITE_REPLY_RE = re.compile(r"(?:replies|answers)\b", re.IGNORECASE)
_NOUN_OPENERS = frozenset(
    {
        "the", "a", "an", "his", "her", "their", "its", "my", "your", "our", "this", "that",
        "these", "those", "any", "no", "some", "all", "both", "several", "many", "few",
    }
)  # fmt: skip
_PREPOSITIONS = frozenset({"of", "from", "in", "at", "on", "with", "for", "by", "near", "to"})


def _reply_is_noun(words: list[str]) -> bool:
    """True when the words before 'replies' or 'answers' open a noun phrase that runs up to
    it: a determiner or a possessive with no preposition after it."""
    last = -1
    for i, w in enumerate(words):
        low = w.lower()
        if low in _NOUN_OPENERS or low.endswith(("'s", "\u2019s", "s'", "s\u2019")):
            last = i
    return last >= 0 and not any(w.lower() in _PREPOSITIONS for w in words[last + 1 :])


# A leading act phrase's preposition, and what may come before it at a clause's start.
_LEADING_PREPOSITION_RE = re.compile(r"(?:following|after|upon|before)\b", re.IGNORECASE)
_CLAUSE_OPEN_RE = re.compile(r"(?:^|[,;:]|[.!?]\s)\W*$")


def _second_act_at(flat_claim: str) -> int | None:
    """Where the claim's second act starts (`_SECOND_ACT_RE`; in a claim that quotes a
    message, a reply verb after another act or a quote, or an act verb after another act
    verb), or None for a claim of one act."""
    bare = _unquoted(flat_claim)
    first_time = _ANY_TIME_RE.search(bare)
    # A leading "After the call," clause that ends at a comma right before the time that opens
    # the main clause leaves the time to the main clause, as for `_LEADING_ACT_RE` ('After the
    # call, at 9:10 p.m., PETROV wrote'; CodeRabbit review on #289).
    at = [
        m.start()
        for m in _SECOND_ACT_RE.finditer(bare)
        if not (
            _LEADING_PREPOSITION_RE.match(bare, m.start())
            and _CLAUSE_OPEN_RE.search(bare[: m.start()])
            and (first_time is None or m.start() < first_time.start())
            and _main_clause_after_time(bare, m.start())
        )
    ][:1]
    at += [
        m.start() for m in _AFTER_CLAUSE_RE.finditer(bare) if _after_clause_act(flat_claim, bare, m)
    ][:1]
    at += [
        m.start()
        for m in _LEADING_ACT_RE.finditer(bare)
        if (first_time is None or m.start() < first_time.start())
        and not _main_clause_after_time(bare, m.end())
    ][:1]
    quotes = list(_QUOTE_SPAN_RE.finditer(flat_claim))
    if quotes:
        for m in _REPLY_VERB_RE.finditer(bare):
            before = bare[: m.start()]
            if _ACT_BEFORE_REPLY_RE.search(before) or any(q.end() <= m.start() for q in quotes):
                at.append(m.start())
                break
    # A participle or a relative clause describes the same act: 'sent SUBJECT-4 an iMessage
    # ... asking, "..."', 'received a text that said "..."' (v5 V002, V013). In a claim with
    # no quote too: 'REYES sent a picture and PETROV called REYES' (Claude review on #283).
    verbs = [
        m
        for m in _SECOND_ACT_VERB_RE.finditer(bare)
        if not m.group().casefold().endswith("ing")
        and not (
            _RELATIVE_BEFORE_RE.search(bare[: m.start()])
            and m.group().casefold() not in _ALWAYS_ANOTHER_ACT
        )
    ]
    if len(verbs) > 1 and not _SAME_TIME_RE.search(bare):
        at.append(verbs[1].start())
    return min(at) if at else None


# Two acts the claim puts at one time: 'received a call ... at the same moment the SECOND
# PHONE placed a call' (v5 V053). The one clock time dates both.
_SAME_TIME_RE = re.compile(
    r"\bat\s+(?:the\s+same|that\s+same|about\s+the\s+same)\s+(?:moment|time|minute)\b|"
    r"\bsimultaneously\b",
    re.IGNORECASE,
)


# Where a clause ends after a quote: a clock time past it belongs to the next clause.
# The colon of "9:05" and the dots of "a.m." and "p.m." end no clause ('wrote "You there?" at
# 9:05 a.m. on ...'; fidelity validation, Android 13 D063).
# A dot is part of "a.m." only where an "m" follows the letter: "Phone A." and "Exhibit A."
# end their clause (Claude duet on 4f5c8a9). The period after "a.m." or "p.m." ends the clause
# too, unless the same time phrase goes on right after it: a date or weekday ("on March 3",
# "March 3", "Monday"), a zone ("EDT", "(ET)", "Eastern"), "in the evening" or "that night".
# Anything else after it (a capital, a lowercase word, a dash, a bracket, a bare time, a line
# break) starts the next clause ('wrote "ok" at 9:00 p.m. at 9:10 p.m. on March 3, 2026
# REYES called him'; Claude review and Claude duet on #303).
_AM_PM_GOES_ON = (
    r"\s*(?:\(\s*)?(?:(?-i:on\b|in\s+the\s+(?:morning|afternoon|evening|night)\b|"
    r"that\s+(?:day|night|morning|afternoon|evening)\b|local\b)|"
    r"(?:eastern|central|mountain|pacific|atlantic)\b|[ecmp][sd]?t\b|utc\b|gmt\b|"
    r"(?:january|february|march|april|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b|may(?=\s+\d)|"
    r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b)"
)
_CLAUSE_END_RE = re.compile(
    r"[,;]|(?<!\d):(?!\d)|(?!(?<=\b[ap])\.m\b)(?<!\b[ap]\.m)\.|"
    rf"(?<=\b[ap]\.m\.)(?!{_AM_PM_GOES_ON})|"
    r"\band\b|\bbut\b",
    re.IGNORECASE,
)


_TIME_AS_MODIFIER_RE = re.compile(
    r"(?:\b(?:the|a|an|this|that|these|those|his|her|their|its|my|your|our)|['\u2019]s?)\s+"
    r"(?:(?:about|approximately|roughly|around)\s+)?$",
    re.IGNORECASE,
)


_RANGE_JOIN_RE = re.compile(r"\s*(?:-|\u2013|\u2014|to|until|till|through|thru)\s*", re.IGNORECASE)
_RANGE_AND_RE = re.compile(r"\s*and\s*", re.IGNORECASE)
_BETWEEN_BEFORE_RE = re.compile(r"\bbetween\s+(?:about\s+|approximately\s+)?$", re.IGNORECASE)


def _one_range(bare: str, first: re.Match[str], second: re.Match[str]) -> bool:
    """Whether two clock times are the ends of one range: joined by a dash, "to", "until" or
    "through", or by "and" after "between"."""
    gap = bare[first.end() : second.start()]
    if _RANGE_JOIN_RE.fullmatch(gap):
        return True
    return bool(_RANGE_AND_RE.fullmatch(gap)) and bool(
        _BETWEEN_BEFORE_RE.search(bare, 0, first.start())
    )


def _times_in_first_clause(bare: str, quote_end: int, at: int, quote_start: int = -1) -> bool:
    """Whether every clock time comes before the second act and before the end of the quoted
    message's own clause: 'REYES wrote "..." and, at 9:04 p.m., PETROV called her' times the
    call, not the quote."""
    rest = _CLAUSE_END_RE.search(bare, quote_end, at)
    cut = rest.start() if rest is not None else at
    times = list(_ANY_TIME_RE.finditer(bare))
    # a time a determiner or a possessive opens names another record ('wrote "ok" to the 9:10
    # p.m. message PETROV sent', 'an hour before the 9:10 p.m. call'): the clause ends there
    # (Claude review on #303)
    for t in times:
        if quote_end <= t.start() < cut and _TIME_AS_MODIFIER_RE.search(bare, 0, t.start()):
            cut = t.start()
            break
    # a second clock time after the quote, in the clause, belongs to another act unless the
    # two are one range ("from 9:00 to 9:10 p.m.", "between 9:00 and 9:10 p.m.", "9:00-9:10")
    # ('wrote "ok" at 9:00 p.m. on March 3 at 11:40 p.m. REYES called him'; Claude duet on
    # 2db35a0, #303)
    after = [t for t in times if quote_end <= t.start() < cut]
    # so does one after the quote beside one before it in the same clause ('at 9:00 p.m.
    # PETROV wrote "ok" at 11:40 p.m. REYES called him'; Grok round 3 note, Claude duet on
    # 576ccc8, #303)
    # ("p.m. PETROV": the dot after p.m. before a name is read as one clause, safe side)
    before = [t for t in times if t.end() <= quote_start]
    if after and before and _CLAUSE_END_RE.search(bare, before[-1].end() + 1, quote_start) is None:
        after = [before[-1], *after]
    for first, second in pairwise(after):
        if not _one_range(bare, first, second):
            cut = second.start()
            break
    return all(m.end() <= at for m in times) and all(
        m.end() <= cut or m.start() < quote_end for m in times
    )


def _quote_span(flat_claim: str, quote: str) -> tuple[int, int] | None:
    """Where the row's quote is in the claim: the one quoted span whose words are exactly the
    quote, never a part of a word or of another quote ("pic" in "picture"). None when no span,
    or more than one, holds it."""

    def words(text: str) -> str:
        # punctuation the claim puts inside the marks ("on my way," / "Got it.") is not part
        # of what the model quotes (Claude review on #283)
        return " ".join(re.sub(r"[\s,.;:!?\u2026]+$", "", _nfc(text)).split()).casefold()

    want = words(quote)
    if not want:
        return None  # a quote of punctuation alone is no quote code can place
    spans = [
        (m.start(), m.end())
        for m in _QUOTE_SPAN_RE.finditer(flat_claim)
        if words(m.group()[1:-1]) == want
    ]
    return spans[0] if len(spans) == 1 else None


def _clock_time_of_another_act(
    claim_text: str, range_words: str, quote: str = "", names: Collection[str] = ()
) -> bool:
    """Whether a clock-time range may belong to another act than the records it would time.
    A range of whole days is not refused here: a day dates both acts. Refused: a quoted
    message an answer answered (`_ANSWERED_QUOTE_RE`); and in a claim of two acts
    (`_second_act_at`), every row but a quoted row whose quote is the one quoted span before
    the second act, with every clock time in its first clause ('At 9:10 p.m. PETROV wrote
    "...", then went offline'). A row with no quote is refused, since code cannot tell which
    act it times. The act after the first gets no range of its own: "after which" sets no end,
    so any end code chose could fail a true claim (Claude review on #283 and #285). `names`
    are the names the case's records give, as the claim writes them (`_main_clause_quote`)."""
    if not _ANY_TIME_RE.search(_unquoted(_flat(_nfc(range_words)))):
        return False
    flat = _flat(_nfc(claim_text))
    bare = _unquoted(flat)
    if _answers_a_quote(flat):
        return True
    if quote.strip() and (span := _quote_span(flat, quote)) is not None:
        # A quoted row keeps a clock time only when that time stands in the quote's own
        # sentence: another sentence's time is another act's ('At 4:00 p.m., after REYES left
        # the group! PETROV texted "..."', Claude duet on d0fc27f).
        start, stop = _quote_sentence(bare, span)
        if not _range_time_after(bare, start, range_words, stop):
            return True
        if _time_has_its_own_act(flat, bare, start, span, range_words, names):
            return True
    if (
        quote.strip()
        and (span := _quote_span(flat, quote)) is not None
        and _in_after_clause(flat, span, range_words, names)
    ):
        return True
    if (
        quote.strip()
        and (span := _quote_span(flat, quote)) is not None
        and _second_act_at(flat) is None
        and not _SEND_SAY_WORD_RE.search(_quote_clause(bare, span[0]))
        and not _PASSIVE_SEND_AFTER_RE.match(bare, span[1])
    ):
        # In a claim of one act, a quote keeps a clock time only when a send or say word governs
        # it: one from a closed list in the quote's own clause before it ("SUBJECT-1 wrote on
        # Skype, "..."", "a text message reading, "...""), or the quote directly followed by
        # "was sent", "was received" or "was written" ("SUBJECT-1's WhatsApp message "..." was
        # sent at"). "after his "sure"", "called REYES about "sure"", "despite "sure"" and
        # "did not write "ok"" time no act of that quote (validation overseer probes runs 5 and
        # 6 on ac8595b and 6f81660, #303).
        return True
    at = _second_act_at(flat)
    if at is None:
        return False
    if quote.strip():
        span = _quote_span(flat, quote)
        if span is not None and _main_clause_quote(flat, span, names, range_words):
            return False
        return not (
            span is not None
            and span[1] <= at
            and _times_in_first_clause(bare, span[1], at, span[0])
            and _plain_before_quote(bare, span[0], range_words, names)
        )
    # A row with no quote (a call, an event, or a message the model gave no quote for) could be
    # either act's: code cannot tell which act it times, so it keeps no time in a claim of two
    # acts (Claude review rounds 8 to 15 on #283 and #285: each narrower rule left a wording
    # where a later call, picture or message got the first act's minute).
    return True


# An act clause set off by commas after the clock time, before the main clause: 'at about 4:00
# p.m., after SUBJECT-2 requested a ride, the SECOND PHONE received the text "..."' (v5 V025).
# The time is the main clause's; the clause's own act has none.
_EMBEDDED_ACT_CLAUSE_RE = re.compile(
    r",\s*(?P<w>after|before)\s+[^,;:.!?\"\u201c\u201d]*,", re.IGNORECASE
)


# Before a set-off act clause: a plain date ("July 22, 2024", "Monday, March 3", "3/7/2026")
# beside the range's own words, and lead words that change nothing ("On", "at", "about").
_LEAD_DATE_RE = re.compile(
    rf"(?:\b(?:{_WD_RE}),?\s+)?\b(?:{_MONTH_RE})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?!:)"
    r"(?:,?\s+\d{4})?|\b\d{1,2}/\d{1,2}/\d{4}\b",
    re.IGNORECASE,
)
_LEAD_REST_RE = re.compile(
    r"[\s,]*(?:(?:on|at|about|around|approximately|roughly)\b[\s,]*)*", re.IGNORECASE
)


def _plain_lead(lead: str, range_words: str) -> bool:
    """Whether the words before a set-off act clause are the range's own words, as written,
    and a plain date, with only "on", "at", "about", "around", "approximately" or "roughly"
    and commas beside them. Any other word ("Before", "Not", "An hour after", another act)
    may move the time off the quote's act."""
    r = _unquoted(_flat(_nfc(range_words))).strip().rstrip(",")
    if not r:
        return False
    found = re.search(re.escape(r), lead, re.IGNORECASE)  # in the lead itself, never casefolded
    if found is None:
        return False
    rest = lead[: found.start()] + " " + lead[found.end() :]
    # one date at most: two ("on March 3, 2026, March 9, 2026") may give the range two days
    # (overseer probe run 4 on adb47f3)
    rest, dates = _LEAD_DATE_RE.subn(" ", rest)
    return dates <= 1 and bool(_LEAD_REST_RE.fullmatch(rest))


# A send or say word that governs a quote in a claim of one act (`_clock_time_of_another_act`),
# and the passive shape right after the quote ("... "..." to SUBJECT-2 was sent at")
_SEND_SAY_WORD_RE = re.compile(
    r"\b(?:wrote|sent|texted|messaged|received|replied|responded|answered|told|asked|said"
    r"|stated|reacted|stating|asking|saying|writing|sending|writes|sends"
    r"|texts|messages|replies|replying|responds|responding|answers|answering|says|states|asks"
    r"|tells|telling|reacts|reacting|receives|receiving|texting|messaging)\b"
    # "read" is a say word only right after a message noun, or its "to/from X" ("a text
    # message reading", "an iMessage to SUBJECT-4 reading"): after a person or "was" it is a
    # read receipt, an act after the sending (overseer probe run 7 on 0b88c3d)
    r"|\b(?:text|message|sms|imessage|e-?mail|dm|note|post|reply)s?"
    r"(?:\s+(?:to|from)\s+[^,;:.\"\u201c]{1,40}?)?,?\s+(?:read|reads|reading)\b",
    re.IGNORECASE,
)
_PASSIVE_SEND_AFTER_RE = re.compile(
    r"(?:\s+to\s+[\w-]+)?,?\s+(?:was|were)\s+(?:sent|received|written)\b", re.IGNORECASE
)


_SUBORDINATE_LEAD_RE = re.compile(
    r"\s*(?:after|before|despite|with|without|since|because|once|while|although|though|about"
    r"|regarding|in|on|upon|following|until|till|unless|if|when|as|for|over|past)\b",
    re.IGNORECASE,
)


def _quote_clause(bare: str, quote_start: int) -> str:
    """The words of the quote's own clause before its opening mark, punctuation right before
    the quote aside: from the last clause break other than a comma (`_CLAUSE_END_RE`), so an
    appositive ("wrote to REYES, his brother, "..."") stays in the clause. A comma-set phrase
    a subordinating word or preposition opens ("despite "..."", "with "..." in hand") is a
    clause of its own."""
    head = bare[:quote_start].rstrip(" ,:;\t\r\n")
    breaks = [b for b in _CLAUSE_END_RE.finditer(head) if b.group() != ","]
    clause = head[breaks[-1].end() :] if breaks else head
    last = clause.rsplit(",", 1)[-1]
    return last if _SUBORDINATE_LEAD_RE.match(last) else clause


def _plain_before_quote(
    bare: str, quote_start: int, range_words: str, names: Collection[str] = ()
) -> bool:
    """Whether the words from the sentence's start to the quote are the plain main-clause
    shape (`_plain_main_clause_re`), after the range's own words, one plain date and lead
    words ("on", "at", "about") are taken out: 'At 9:10 p.m. PETROV wrote "..."', 'SUBJECT-3
    wrote "..." at 9:05 a.m.'. A joining word, a participle or a possessive before the quote
    ('having received "..."', 'because REYES had written "..."', 'after REYES's "..."') may
    make the quote another act's, so the time is not kept (validation overseer probe run 5 on
    ac8595b, #303)."""
    start = 0
    for end in _SENTENCE_END_RE.finditer(bare, 0, quote_start):
        start = end.end()
    words = bare[start:quote_start]
    r = _unquoted(_flat(_nfc(range_words))).strip().strip(",")
    if r and (found := re.search(re.escape(r), words, re.IGNORECASE)) is not None:
        words = words[: found.start()] + " " + words[found.end() :]
    words, dates = _LEAD_DATE_RE.subn(" ", words)
    lead = _LEAD_REST_RE.match(words)
    main = words[lead.end() if lead else 0 :]
    written = tuple(sorted({n for n in names if n.strip()}, key=lambda n: (-len(n), n)))
    unnamed = main
    for n in written:
        unnamed = re.sub(rf"(?<![\w-]){re.escape(n)}(?![\w-])", " ", unnamed)
    return (
        dates <= 1
        and bool(_plain_main_clause_re(written).fullmatch(main))
        and not _MAIN_TIME_WORD_RE.search(main)
        and not re.search(r"\d", unnamed)
    )


def _main_clause_quote(
    flat_claim: str, span: tuple[int, int], names: Collection[str] = (), range_words: str = ""
) -> bool:
    """True when the claim's only second act is one comma-set "after/before X verbed" clause
    that comes after every clock time, and the quoted row's quote is in the main clause after
    it, with no other second act: blanking that clause leaves a claim of one act. A row with
    no quote is still refused, since it may time the clause's act (fidelity validation on
    v5 V025)."""
    bare = _unquoted(flat_claim)
    clauses = [
        m
        for m in _EMBEDDED_ACT_CLAUSE_RE.finditer(bare)
        if (a := _AFTER_CLAUSE_RE.match(bare, m.start("w"))) is not None
        and _after_clause_act(flat_claim, bare, a)
    ]
    if len(clauses) != 1:
        return False
    c = clauses[0]
    times = list(_ANY_TIME_RE.finditer(bare))
    if not times or any(t.end() > c.start() for t in times) or span[0] < c.end():
        return False
    # Only a plain main clause keeps the leading time: a subject, one act verb, an optional
    # recipient and message noun, the quote, then closing punctuation alone ("the SECOND
    # PHONE received the text "..."", V025). Any other word may put the quote's own act at
    # another time ("on the 21st", "eventually", "waited an hour and wrote"), so a list of
    # words that rule a time out never closes it (Claude duet on e85a1b5 and 576ccc8, #303).
    main = bare[c.end() : span[0]]
    written = tuple(sorted({n for n in names if n.strip()}, key=lambda n: (-len(n), n)))

    def dates_its_act(words: str) -> bool:
        # The word refusal reads the words with the names in them (a name never hides a time
        # word); only a digit inside a name ("SUBJECT-2") is not a time.
        unnamed = words
        for n in written:
            unnamed = re.sub(rf"(?<![\w-]){re.escape(n)}(?![\w-])", " ", unnamed)
        return bool(_MAIN_TIME_WORD_RE.search(words) or re.search(r"\d", unnamed))

    # The whole sentence has one form (validation overseer probe run 3 on fa6cada, #303):
    # before the set-off clause, the range's own words and a plain date alone ("Before 9:10
    # p.m.", "An hour after 9:10 p.m." and "At 9:10 p.m. REYES logged off and" are refused);
    # the set-off clause after its "after" or "before" holds no time word ("after REYES
    # called him the next morning"); and the main clause is plain.
    if (
        not _plain_lead(bare[: c.start()], range_words)
        or dates_its_act(bare[c.end("w") : c.end()])
        or not _plain_main_clause_re(written).fullmatch(main)
        or not _QUOTE_TAIL_RE.fullmatch(flat_claim[span[1] :])
        or dates_its_act(main)
    ):
        return False
    blanked = (
        flat_claim[: c.start()] + "," + " " * (c.end() - c.start() - 1) + flat_claim[c.end() :]
    )
    return _second_act_at(blanked) is None


def _answers_a_quote(flat_claim: str) -> bool:
    """Whether a quoted message in the claim is what an answer answered (`_ANSWERED_QUOTE_RE`,
    or an asked quote in a claim with a reply verb)."""
    return bool(
        _ANSWERED_QUOTE_RE.search(flat_claim)
        or (_ASKED_QUOTE_RE.search(flat_claim) and _REPLY_VERB_RE.search(_unquoted(flat_claim)))
    )


# What a message refers to is another act, and when the claim times it ("the message ... was
# referring to the picture REYES sent at about 8:10 p.m.") the stated time may be that act's.
_REFERS_RE = re.compile(r"\b(?:refers|referred|referring|refer)\b", re.IGNORECASE)

_DAY_WORD_RE = re.compile(rf"\b(?:{_WD_RE}|noon|midnight|today|yesterday|tonight)\b", re.I)
# A plain main clause after a comma-set act clause (`_main_clause_quote`), every slot closed
# (validation overseer probes on 27fd5f0 and 1e841b3, #303): a subject, one send or receive
# verb, then an optional recipient and message noun ("the text", "a WhatsApp message": a named
# app only), up to the quote's opening mark. A subject or recipient is a pronoun, "the" and a
# role noun, or a name the case's records give (`names`: a person the expert created or an
# alias of theirs, a phone's name, as the claim writes it, with or without "the"). A word in
# capitals the records do not give ("MONDAY PETROV wrote", "PETROV ALREADY wrote") is no name,
# so it fails the shape whatever list it is on. The verb is a plain past form that times the
# message's own sending or receipt: "forwarded", "drafted", "deleted" or "did not write" may
# put the quote's message at another time.
_MAIN_ROLE = r"(?:user|owner|phone|device|handset|caller|sender|recipient|subject|target|account)"
_MAIN_SEND_VERB = r"(?:wrote|sent|texted|messaged|received|replied|responded|answered)"
_MAIN_APP = (
    r"(?-i:WhatsApp|Telegram|Signal|Viber|Messenger|iMessage|SMS|MMS|Snapchat|Instagram|Wickr"
    r"|Kik|Teams|LINE|WeChat|Skype|Facebook|Discord|Slack)"
)


@functools.lru_cache(maxsize=256)
def _plain_main_clause_re(names: tuple[str, ...]) -> re.Pattern[str]:
    """The plain main clause's shape, its name slots holding only `names` (exact, as written)."""
    name = (
        r"(?:the\s+)?(?-i:" + "|".join(re.escape(n) for n in names) + r")(?![\w-])"
        if names
        else r"(?!)"
    )
    subject = rf"(?:{name}|he|she|they|i|we|you|the\s+{_MAIN_ROLE})"
    recipient = rf"(?:(?:to|from)\s+)?(?:{name}|him|her|them|me|us|the\s+{_MAIN_ROLE})"
    return re.compile(
        rf"\s*{subject}\s+{_MAIN_SEND_VERB}"
        rf"(?:\s+{recipient})?"
        rf"(?:\s+(?:the|a|an)\s+(?:{_MAIN_APP}\s+)?(?:text|message|reply|sms|imessage|e-?mail"
        r"|dm|note)s?)?"
        rf"(?:\s+(?:to|from)\s+(?:{name}|him|her|them|the\s+{_MAIN_ROLE}))?"
        r"\s*[,:]?\s*",
        re.IGNORECASE,
    )


def forget_names() -> None:
    """Drop the case's names and identifiers kept in memory: on a lock, and when an audit ends (an
    audit still on its claim when the case is locked reads them once more)."""
    _identifier_patterns.cache_clear()
    _plain_main_clause_re.cache_clear()
    re.purge()  # Python keeps the text of the last patterns compiled, names and all


encryption.on_lock(forget_names)


# Beside the shape, a refusal over the whole main clause, in any case: a date, weekday, month,
# part of day, number or time word may put the quote's act at another time (validation
# overseer, 2026-12-20: shape and refusal together, so a miss in one is caught by the other)
_MAIN_TIME_WORD_RE = re.compile(
    rf"\b(?:{_WD_RE}|{_MONTH_RE}|today|tomorrow|tonight|yesterday|morning|afternoon|evening"
    r"|night|noon|midnight|dawn|dusk|daybreak|sunrise|sunset|nightfall|overnight|later|earlier"
    r"|eventually|soon|thereafter|afterwards?|subsequently|next|following|then|finally|ago"
    r"|before|after|until|till|since|meanwhile|again|once|last|first|hours?|minutes?|days?"
    r"|weeks?|months?|years?|weekend|holiday|christmas|eve|not|never|no)\b",
    re.IGNORECASE,
)
# after the quote's closing mark: closing punctuation alone
_QUOTE_TAIL_RE = re.compile(r"[\s.,;:!?\u2026\"'\u201d\u2019)\]]*")


def _times_what_it_refers_to(text: str) -> bool:
    """Whether the words after a refer word hold a date, a day or a clock time: the claim
    then times the act a message refers to, and its one stated time may be that act's.
    "referring to the search" names no time, so the claim's own date stays the message's."""
    bare = _unquoted(_flat(_nfc(text)))
    m = _REFERS_RE.search(bare)
    if m is None:
        return False
    tail = bare[m.end() :]
    return any(
        r.search(tail)
        for r in (
            _DATE_RE, _NUM_DATE_RE, _TIME_RE, _TIME24_RE, _RELATIVE_DAY_RE, _RELATIVE_TIME_RE,
            _DAY_WORD_RE,
        )
    )  # fmt: skip


# The word right before an open range's one date: "before May 1", "on or after", "since".
_OPEN_EDGE_BEFORE_RE = re.compile(r"\b(?:before|prior\s+to|until|after|since)\s+$", re.IGNORECASE)
_CALL_WORD_RE = re.compile(
    r"\b(?:calls?|called|calling|phoned|phoning|rang|dialed|dialled|voicemails?)\b", re.IGNORECASE
)
# "never texted X" or "never spoke with X": one kind of contact. The absence check reads
# messages and calls alike, so the words keep code from filling either scope (Codex on #169).
_MESSAGE_WORD_RE = re.compile(
    r"\b(?:texts?|texted|texting|messages?|messaged|messaging|wrote|writes?|written|writing|"
    r"chats?|chatted|chatting|dms?|dm'?d|e-?mails?|e-?mailed|e-?mailing|replied|replies|"
    r"spoke|speak|speaks|speaking|spoken|talked|talks?|talking)\b",
    re.IGNORECASE,
)
# A call-only absence or count names calls only as a noun ("no call history with X", "four
# calls with X"). A verb or a word for one side or one kind of call ("never called X", "calls
# from X", "missed calls", "a voicemail") is a scope the absence check cannot keep: it reads
# calls both ways and of every kind.
_CALL_NOUN_RE = re.compile(r"\bcalls?\b", re.IGNORECASE)
# Verbs for what one side did with a call, or how a call ended ("initiated two calls", "took
# the call", "picked up", "accepted"): a count or absence of them reads one side or one kind,
# not every call both ways (Claude review on #287). Shared with `_ONE_WAY_CALL_RE`.
_ONE_SIDE_CALL_VERBS = (
    r"placed|placing|made|making|returned|returning|missed|missing|answer\w*|unanswered|"
    r"declin\w*|reject\w*|initiat\w*|originat\w*|took|take|takes|taken|taking|"
    r"pick(?:ed|s|ing)?\s+up|accept\w*|ignor\w*|drop(?:s|ped|ping)?|screen(?:s|ed|ing)|"
    r"attempt\w*|connect(?:s|ed|ing)?|complet\w*|fail(?:s|ed|ing)?|block\w*|"
    r"hung\s+up|hang(?:s|ing)?\s+up|redirect\w*|divert\w*|transferr?\w*"
)
_CALL_ONE_SIDE_RE = re.compile(
    r"\b(?:calls?\s+(?:from|to|by|made|placed|received)|"
    + _ONE_SIDE_CALL_VERBS
    + r"|dialed|dialled|video|audio|facetime|voice)\b",
    re.IGNORECASE,
)
# "no calls or communications with X": calls and contact of any kind, a scope wider than the
# call log (CodeRabbit on #287).
_CONTACT_WORD_RE = re.compile(
    r"\b(?:contact\w*|communicat\w*|correspond\w*|interact\w*|exchang\w*)\b", re.IGNORECASE
)


# A text message app or kind ("calls or SMS", "iMessages"), or words for the phone's own
# call app ("telephone calls", "calls in the Phone app"), which a call-only absence reading
# every app's calls does not keep (Claude review on #287).
_CALL_SCOPE_WORD_RE = re.compile(
    r"\b(?:sms|mms|rcs|i-?messages?|text[\s-]?messages?|tele\s?phones?|cellular|landline|"
    r"dialer|apps?)\b"
    # "no calls on Phone": the phone's own call app, which `_named_apps` does not read as an app
    # (CodeRabbit on #289)
    r"|\b(?:on|in|via|over|through|using|from)\s+(?:the\s+|its\s+|his\s+|her\s+|their\s+)?"
    r"phone\b",
    re.IGNORECASE,
)


# A call-only absence or count names calls as a noun only: every call word comes right after a
# determiner or a number ("no calls", "no call history", "any calls", "four calls", "13 calls").
# Any other word before it may make "call" a verb with a side ("did not call X", "never calls
# X", "did not at all call X"), which a call-only absence or count reading both directions does
# not keep (Claude review and CodeRabbit on #287).
# (`_CALL_NOUN_BEFORE_RE` is defined after `_NUMBER_WORDS`, below.)


_AND_JOIN_RE = re.compile(r"\band\b|&", re.IGNORECASE)
# A month name as a word: a full name in any case ("April", "april", "APRIL"), or a short form
# with its period ("Apr."). "may" and "march" are verbs too, so in lowercase they count only
# after a word that dates them ("in may", "during march", "since may"; `_bare_months`).
_FULL_MONTHS = [m for m in _MONTHS if len(m) > 4 or m in ("may", "june", "july")]
_SHORT_MONTHS = [m for m in _MONTHS if m not in _FULL_MONTHS]
_BARE_MONTH_RE = re.compile(
    r"\b(?:"
    + "|".join(_FULL_MONTHS)
    + "|"
    + "|".join(re.escape(m + ".") for m in _SHORT_MONTHS)
    + r")(?!\w)",
    re.IGNORECASE,
)
_VERB_MONTHS = ("may", "march")
# before lowercase "may" or "march" these words do not date them: "this may show", "near
# march's end" stays a verb or a noun (CodeRabbit on #287)
_NOT_VERB_MONTH_LEAD_RE = re.compile(r"\b(?:this|near|within|to|and|or)\s+$", re.IGNORECASE)
# a numeric date ("3/7/2026", "3/7", "2026-03-07", "3-7-2026"), counted as a period
_NUM_PERIOD_RE = re.compile(
    r"\b(?:\d{1,2}/\d{1,2}(?:/\d{2,4})?|\d{4}-\d{1,2}-\d{1,2}|\d{1,2}-\d{1,2}-\d{2,4})\b"
)
_NUM_RANGE_GAP_RE = re.compile(r"\s*(?:to|through|thru|until|till|-|–)\s*", re.IGNORECASE)
_FROM_BEFORE_RE = re.compile(r"\bfrom\s+$", re.IGNORECASE)


def _numeric_periods(bare: str) -> int:
    """How many periods a claim writes as numeric dates: each date is one, and "from 3/7/2026
    to 3/14/2026" or "between 3/7/2026 and 3/14/2026" is one range (CodeRabbit on #287)."""
    nums = list(_NUM_PERIOD_RE.finditer(bare))
    if len(nums) == 2:
        gap, before = bare[nums[0].end() : nums[1].start()], bare[: nums[0].start()]
        if (_NUM_RANGE_GAP_RE.fullmatch(gap) and _FROM_BEFORE_RE.search(before)) or (
            re.fullmatch(r"\s*and\s*", gap, re.IGNORECASE) and _BETWEEN_BEFORE_RE.search(before)
        ):
            return 1
    return len(nums)


_MONTH_LEAD_RE = re.compile(
    r"\b(?:in|of|by|to|or|and|since|until|till|through|thru|after|before|during|throughout|"
    r"early|late|mid|about|around|approximately|circa|near|within|last|next|this)[\s-]+$",
    re.IGNORECASE,
)


# after "this", "to", "and" or "or", lowercase "may" and "march" are verbs only before a word
# from these short lists ("this may show", "or may in fact", "and march to the station"); any
# other word ("or may this year", "or may in spring 2026", "or march next year") may date
# the month, so the claim counts it (CodeRabbit on #287)
_MODAL_MAY_NEXT_RE = re.compile(
    r"\s+(?:[^\W\d_]+ly\s+)?(?:be|have|not|also|still|well|never|only|even|just|indeed|in\s+fact|show|suggest|"
    r"indicate|explain|mean|reflect|call|text|contact|say|claim|argue|dispute|testify|appear|"
    r"seem|help|prove|support|establish|need|want|know|recall|remember|deny|admit|contend|"
    r"assert|account|confirm|tell|affect)\b",
    re.IGNORECASE,
)
# day ordinals written as words ("the third", "the twenty-first"), so "march on the third"
# and "march on the last day" date the month while "march on with the group" stays a verb
# (CodeRabbit on #287)
_ORDINAL_UNIT = r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth)"
_ORDINAL_DAY_WORD = (
    r"(?:(?:twenty|thirty)[-\s]?" + _ORDINAL_UNIT + r"|tenth|eleventh|twelfth|thirteenth|"
    r"fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|nineteenth|twentieth|thirtieth|"
    + _ORDINAL_UNIT
    + r")"
)
_VERB_MARCH_NEXT_RE = re.compile(
    r"\s+(?:to|into|through|down|up|along|toward|towards|across|past|off|away|with|together|"
    r"out|back|forward|on(?!\s+(?:the\s+)?(?:\d|"
    + _ORDINAL_DAY_WORD
    + r"\b|(?:last|next|final|following|previous|prior|same|end|middle)\b|(?:"
    + _WD_RE
    + r")\b)))\b",
    re.IGNORECASE,
)


def _bare_months(bare: str) -> list[re.Match[str]]:
    """Month names in a claim's words, without the verbs "may" and "march" in lowercase. After
    "this", "to", "and" or "or" a lowercase "may" or "march" is a verb only before a word from
    a short list, so "on March 7, 2026 or may" and "or may in spring 2026" still name May
    (CodeRabbit on #287)."""
    return [
        m
        for m in _BARE_MONTH_RE.finditer(bare)
        if m.group(0) not in _VERB_MONTHS
        or (
            _MONTH_LEAD_RE.search(bare[: m.start()])
            and (
                not _NOT_VERB_MONTH_LEAD_RE.search(bare[: m.start()])
                or not (_MODAL_MAY_NEXT_RE if m.group(0) == "may" else _VERB_MARCH_NEXT_RE).match(
                    bare, m.end()
                )
            )
        )
    ]


_BETWEEN_BEFORE_RE = re.compile(r"\bbetween\s+$", re.IGNORECASE)
# a list of day numbers before a month: "on 7 and 14 March 2026", "the 7th, 14th or 21st of
# March" (CodeRabbit on #287); "between 7 and 14 March" passes as one range (the filler does
# not read day-first dates, so without model-given parties the claim is still refused)
# a day number in figures or words ("7", "7th", "the seventh"; CodeRabbit on #287)
_DAY_NUM = r"(?:the\s+)?(?:\d{1,2}(?:st|nd|rd|th)?|" + _ORDINAL_DAY_WORD + r"\b)"
# read only in the text just before each month name, so a long claim costs linear time
# words that join one day to the next in a list ("7 and 14", "the seventh as well as the
# fourteenth"; CodeRabbit on #287)
_DAY_JOIN = (
    r"(?:,|&|/|\bor\b|\band\b|\bas\s+well\s+as\b|\bplus\b|\balong\s+with\b|"
    r"\btogether\s+with\b)"
)
_DAY_LIST_BEFORE_RE = re.compile(
    rf"\b{_DAY_NUM}((?:\s*(?:,\s*)?{_DAY_JOIN}\s*(?:on\s+)?{_DAY_NUM})+)\s+(?:of\s+)?$",
    re.IGNORECASE,
)
_MONTH_WORD_RE = re.compile(rf"\b(?:{_MONTH_RE})\b", re.IGNORECASE)
_DAY_LIST_REACH = 200
_ONE_AND_DAY_RE = re.compile(rf"\s*and\s*{_DAY_NUM}", re.IGNORECASE)
# another day number right after a date: "March 7 or 14, 2026", "March 7, 14 and 21", "March
# 7 or on the 14th", and in words "March 7 or the fourteenth", "or the last day" (CodeRabbit
# on #287)
_MORE_DAYS_RE = re.compile(
    r"\s*,?\s*"
    + _DAY_JOIN
    + r"\s*(?:on\s+)?(?:the\s+)?(?:\d{1,2}(?:st|nd|rd|th)?\b(?!\s*:)|"
    + _ORDINAL_DAY_WORD
    + r"\b|last\s+day\b)",
    re.IGNORECASE,
)


_MORE_RELATIVE_DAY_RE = re.compile(
    r"\b(?:today|yesterday|tonight|tomorrow|weekends?|(?:next|following|previous|prior|same)\s+"
    r"(?:day|night|morning|evening|afternoon|weekend|week)|(?:day|weekend|week)\s+"
    r"(?:before|after))\b",
    re.IGNORECASE,
)
# a joining word, then at most a few filler words, right before a relative day: "or the
# following day", "and again the day after", "as well as on the next day"
# ("as well as throughout the following month": CodeRabbit on #289)
_JOINED_BEFORE_RE = re.compile(
    r"(?:\bor|\band|&|\bplus|\bas\s+well\s+as|\balong\s+with|\btogether\s+with|\bnor|\bthen)"
    r"(?:,?\s+(?:again|also|then|on|in|during|until|through|throughout|over|across|within|for|"
    r"all|to|from|or|even|the))*,?\s+$",
    re.IGNORECASE,
)
# a year written alone ("or 2027", "in 2027-2028"); digits inside a phone number written in
# full ("(212) 555-2026", "212 555 2026", "+1 212-555-2026") are not a year (CodeRabbit on #287)
_STRAY_YEAR_RE = re.compile(r"(?<!\d)\b(?:19|20)\d\d\b(?!\d)")
_PHONE_DIGITS_RE = re.compile(
    r"(?<![\w+])(?:\+\d(?:[\s().\-]*\d){7,14}|"  # "+44 20 7946 2026": "+", 8 to 15 digits
    r"(?:\+?\d{1,3}[\s.\-]*)?(?:\(\d{3}\)|\d{3})[\s.\-]*\d{3}[\s.\-]+\d{4})\b"
)
_WEEKDAY_WORD_RE = re.compile(rf"\b(?:{_WD_RE})s?\b", re.IGNORECASE)
# right after a weekday, the date it names: "Saturday, March 7", "Saturday the 7th", "Sat 3/7"
_DATE_AHEAD_RE = re.compile(rf",?\s*(?:the\s+)?(?:(?:{_MONTH_RE})\b|\d)", re.IGNORECASE)
# a day number written alone after a word that dates it: "the 7th", "on 7 or 14", "the
# fourteenth", "on the seventh at noon", "on the 7th only". Only a known noun right after the
# number makes it something else ("the first call", "the 1st report", "on 2 calls"): any other
# word leaves it a day, on the safe side. A day-first date ("on the 7th of March", "on 7 March"),
# a time ("7:30") and part of a numeric date are not loose days either
_NOT_A_DAY_NOUNS = (
    r"calls?|messages?|texts?|times?|reports?|contacts?|attempts?|meetings?|ones?|persons?|"
    r"people|phones?|numbers?|hours?|minutes?|seconds?|weeks?|months?|years?|sessions?|chats?|"
    r"e-?mails?|voicemails?|witness(?:es)?|interviews?|officers?|searche?s?|warrants?|pages?|"
    r"exhibits?|items?|records?|entr(?:y|ies)|rows?|lines?|steps?|things?|places?|accounts?|"
    r"devices?|apps?|groups?|threads?|photos?|pictures?|images?|videos?|files?"
)
_LOOSE_DAY_RE = re.compile(
    r"(?:\b(?:the|on|or|and|nor|through|thru|to|until|till)\s+|[,&]\s*)(?:the\s+)?"
    r"(?P<day>\d{1,2}(?:st|nd|rd|th)?|"
    + _ORDINAL_DAY_WORD
    + r")\b(?![:./\-\u2013]\d)"
    + rf"(?!\s+(?:of\s+)?(?:{_MONTH_RE})\b)"
    + rf"(?!\s+(?:{_NOT_A_DAY_NOUNS})\b)"
    # an hour of a clock range, "between 2 and 3 p.m.", "from 9 to 11 am" (CodeRabbit on #287)
    + r"(?!\s*(?:[ap]\.?\s?m\b|o['\u2019]?clock\b|noon\b|midnight\b))",
    re.IGNORECASE,
)
# one range of two day numbers before its month, "between the seventh and fourteenth of
# March 2026": one period, not a list of days
_DAY_RANGE_OF_MONTH_RE = re.compile(
    rf"\bbetween\s+{_DAY_NUM}\s+and\s+{_DAY_NUM}\s+(?:of\s+)?(?:{_MONTH_RE})\b",
    re.IGNORECASE,
)
# a weekday written as a party's alias is that party only right after "with" or at the start
# of a sentence ("no contact with FRIDAY", "FRIDAY had no contact"); anywhere else ("and on
# FRIDAY", "or around FRIDAY", "between PETROV and FRIDAY") it may be the day, so it counts as
# one, on the safe side (CodeRabbit on #287)
_WEEKDAY_NAME_LEAD_RE = re.compile(r"(?:^\s*|[.;:!?]\s+|\bwith\s+)$", re.IGNORECASE)


def one_absence_period(bare: str, names: Iterable[tuple[int, int]] = ()) -> bool:
    """True when a no-contact claim writes at most one period, a date match or a month, and
    a date match is one day or one range: "from March 7 to March 14, 2026", "between March 7
    and March 14, 2026".
    Two or more matches ("on March 7, 2026 or March 14, 2026", two ranges), two days joined
    by "and" without "between" ("on March 7 and March 14, 2026", which `_DATE_RE` reads as one
    range), a day number after a date ("on March 7 or 14, 2026") or a list of day numbers
    before a month ("on 7 and 14 March 2026") are days or ranges the one
    window may not cover (CodeRabbit on #287). `names` are the spans of the parties' names, so
    a person called April is not read as a month, unless a dating word comes right before it."""
    dates = list(_DATE_RE.finditer(bare))
    if any(_MORE_DAYS_RE.match(bare, d.end()) for d in dates):
        return False
    squeezed = " ".join(bare.split())  # no long space run hides a list from the reach
    for month in _MONTH_WORD_RE.finditer(squeezed):
        lead = max(0, month.start() - _DAY_LIST_REACH)
        days = _DAY_LIST_BEFORE_RE.search(squeezed, lead, month.start())
        if days and not (
            _BETWEEN_BEFORE_RE.search(squeezed[: days.start()])
            and _ONE_AND_DAY_RE.fullmatch(days.group(1))
        ):
            return False
    # a month beside a day or another month ("on March 7, 2026 or in April 2026", "in January
    # 2024 and February 2024", "from January 2024 to March 2024") is a second period too
    months = [
        m
        for m in _MONTH_YEAR_RE.finditer(bare)
        if not any(d.start() <= m.start() < d.end() for d in dates)
    ]
    # a month name without a year ("in March 2026 and in April") is a period too, unless it
    # sits in a date match, a month with its year or one run of months with one year ("In
    # April and May 2023")
    # a party's name is not a month ("no contact with APRIL"), unless a word that dates it
    # comes right before ("or in APRIL", "and APRIL"): that may be the month, so it counts
    names = list(names)
    name_spans = names  # every party name, for the weekday and year scans below
    names = [(a, b) for a, b in names if not _MONTH_LEAD_RE.search(bare[:a])]
    taken = [*names, *(m.span() for m in (*dates, *months, *_MONTH_RUN_RE.finditer(bare)))]
    bare_months = [m for m in _bare_months(bare) if not any(a <= m.start() < b for a, b in taken)]
    nums = _numeric_periods(bare)
    if len(dates) + len(months) + len(bare_months) + nums > 1:
        return False
    # a day number outside every date ("in March 2026 on the 7th or the 14th", "in March 2026
    # on the 7th") names days inside a month the one window may read whole, and two of them
    # are a list of days (CodeRabbit on #287)
    loose = [
        d
        for d in _LOOSE_DAY_RE.finditer(bare)
        if not any(
            a <= d.start("day") < b
            for a, b in (
                *taken,
                *(m.span() for m in _NUM_PERIOD_RE.finditer(bare)),
                *(m.span() for m in _DAY_RANGE_OF_MONTH_RE.finditer(bare)),
                *(m.span() for m in _PHONE_DIGITS_RE.finditer(bare)),
            )
        )
    ]
    # beside a full date too: "on March 7, 2026, and again on the 14th" (Claude review on #287)
    if len(loose) > 1 or (loose and len(dates) + len(months) + len(bare_months) + nums):
        return False
    # a relative day joined on as another day ("or the following day", "and the day after"; "on
    # March 12, 2026, two days after the seizure" names the same day), a weekday that does not name
    # the date right after it ("and again on Friday"; "Saturday, March 7" stays one day) or a
    # year outside every date ("on March 7, 2026 or 2027") is another period the one window may
    # not cover (Claude review on #287)
    if any(
        _JOINED_BEFORE_RE.search(bare[: r.start()])
        for r in (*_RELATIVE_DAY_RE.finditer(bare), *_MORE_RELATIVE_DAY_RE.finditer(bare))
    ):
        return False
    if any(
        not _DATE_AHEAD_RE.match(bare, w.end())
        and not (  # an alias FRIDAY is a name only after "with" or at a sentence start
            any(a <= w.start() < b for a, b in name_spans)
            and _WEEKDAY_NAME_LEAD_RE.search(bare[: w.start()])
        )
        for w in _WEEKDAY_WORD_RE.finditer(bare)
    ):
        return False
    spans = [*taken, *(m.span() for m in _NUM_PERIOD_RE.finditer(bare))]
    spans += name_spans
    spans += [m.span() for m in _PHONE_DIGITS_RE.finditer(bare)]
    years = [
        y for y in _STRAY_YEAR_RE.finditer(bare) if not any(a <= y.start() < b for a, b in spans)
    ]
    if len(years) > 1 or (years and len(dates) + len(months) + len(bare_months) + nums):
        return False
    if dates and dates[0].group(5) and _AND_JOIN_RE.search(dates[0].group(0)):
        return bool(_BETWEEN_BEFORE_RE.search(bare[: dates[0].start()]))
    return True


def _absence_range_dates(bare: str, names: Iterable[tuple[int, int]] = ()) -> list[tuple[int, int]]:
    """The span of the one date a no-contact claim's one window reads (`one_absence_period`):
    a day, or a whole range `_DATE_RE` reads as one match. Any other dates are left in the
    words, so the claim says more than plain contact (CodeRabbit on #287)."""
    dates = list(_DATE_RE.finditer(bare))
    return [dates[0].span()] if len(dates) == 1 and one_absence_period(bare, names) else []


# "from", "to" or "by" before anything but a date ("no call record from X to the TARGET PHONE",
# "four calls, all from X") names one side of the calls, which a call-only absence or count
# reading both directions does not keep; "from March 7 to March 14", "by 3/14/2026" are dates
# (Claude review on #287)
_CALL_DIRECTION_RE = re.compile(
    r"\b(?:from|to|by)\s+(?!\s)(?!(?:the\s+)?(?:\d{1,2}(?:st|nd|rd|th)?\b(?![-\d)])|(?:19|20)\d\d\b|"
    rf"(?:{_MONTH_RE})\b|(?:{_WD_RE})\b|{_ORDINAL_DAY_WORD}\b|"
    r"(?:early|mid|late|end|beginning|start)\b))",
    re.IGNORECASE,
)


def calls_alone(claim_text: str) -> bool:
    """True when the claim's only kind of contact is calls, written as the noun "call" or
    "calls" right after a determiner or a number, never as the first word ("no call history
    with X", "thirteen calls with X"; `_CALL_NOUN_BEFORE_RE`), with no word for messages, for
    one side of a call or for one kind of call, no word for contact of any kind ("calls or
    communications"), no text message app or app word ("calls or SMS", "the Phone app",
    "telephone calls"), no quoted words, and no "by phone" (which may be a text)."""
    # Read with any quoted words too: a quoted word still narrows or widens the scope
    # ('no "missed" calls', 'no calls or "communications"'; CodeRabbit on #287).
    whole = _nfc(claim_text)
    found = list(_CALL_WORD_RE.finditer(whole))
    words = [m.group(0) for m in found]
    return (
        bool(words)
        and all(_CALL_NOUN_BEFORE_RE.search(whole[: m.start()]) for m in found)
        # any quoted words: a quoted app ('no "Telegram" calls') is masked where the claim's
        # apps are read, so a call-only scope is never taken beside a quote (CodeRabbit on #287)
        and _unquoted(whole) == whole
        and all(_CALL_NOUN_RE.fullmatch(w) for w in words)
        and not _MESSAGE_WORD_RE.search(whole)
        and not _CONTACT_WORD_RE.search(whole)
        and not _CALL_SCOPE_WORD_RE.search(whole)
        and not _BY_PHONE_RE.search(whole)
        and not _CALL_ONE_SIDE_RE.search(whole)
        and not _ONE_DIRECTION_RE.search(whole)
        and not _CALL_DIRECTION_RE.search(whole)
    )


# A person written right before a number as theirs: "SUBJECT-2's number, (919) 888-7386",
# "SUBJECT-2's cell phone number (919) 888-7386", "SUBJECT-2 at (919) 888-7386".
_PERSON_S_NUMBER_RE = re.compile(
    r"(?:['\u2019]s\s+(?:(?:cell(?:ular)?|mobile|tele)?\s*phone\s+|cell\s+)?number,?\s*"
    r"|\s+at\s+)",
    re.IGNORECASE,
)
_OFFSET_EDGE_RE = re.compile(
    r"\b(?:minutes?|hours?|days?|nights?|weeks?|months?|years?|shortly|soon|right|just|"
    r"immediately|sometime|long|well)\s+(?:before|after|prior\s+to|since|until)\b",
    re.IGNORECASE,
)


# Apps that place calls of their own, which a phone's call log does not stand in for. Names
# that are also plain words count only as capitalised here or in capitals.
_OTHER_CALL_APPS_RE = re.compile(
    r"\b(?:whats\s?app|telegram|viber|face\s?time|skype|zoom|snapchat|instagram|facebook|kik|"
    r"wickr|threema|discord|wechat|textnow|hangouts|google\s+voice|video)\b",
    re.IGNORECASE,
)
_OTHER_CALL_APPS_CAP_RE = re.compile(
    r"\b(?:Signal|SIGNAL|Line|LINE|Wire|WIRE|Teams|TEAMS|Session|SESSION|Element|ELEMENT|"
    r"Messenger|MESSENGER|Duo|DUO|Meet|MEET)\b"
)


# Messaging, social and mail apps a claim may name, beyond the calling apps above, for the
# missing-app guard only (`LocalAssumptionFiller._names_an_app_the_case_lacks`): "no contact on
# TikTok" on a case with no TikTok was read on every app (Claude review on #265).
_OTHER_MESSAGE_APPS_RE = re.compile(
    r"\b(?:tik\s?tok|groupme|gmail|hotmail|twitter|reddit|tinder|"
    r"grindr|linkedin|kakao\s?talk|wechat|botim|zangi|protonmail|"
    r"proton\s+mail|google\s+chat|marco\s+polo|voxer|zello|pinterest|tumblr|"
    r"xbox|playstation|roblox|venmo|cash\s?app|paypal|zelle)\b",
    re.IGNORECASE,
)
# Those whose names are also plain words count only as capitalised or in capitals, as the
# calling apps do: "the outlook for Friday" or "a steam cleaner" names no app (Claude review on
# #265).
_OTHER_MESSAGE_APPS_CAP_RE = re.compile(
    r"\b(?:Slack|SLACK|Outlook|OUTLOOK|Yahoo|YAHOO|Hinge|HINGE|Bumble|BUMBLE|Imo|IMO|"
    r"Briar|BRIAR|Twitch|TWITCH|Steam|STEAM)\b"
)


def _names_an_app_off_the_case(bare: str) -> bool:
    """True when the words name a calling app, whether or not the case holds it."""
    return bool(_OTHER_CALL_APPS_RE.search(bare) or _OTHER_CALL_APPS_CAP_RE.search(bare))


def _open_range_wording(bare: str) -> bool:
    """True when a no-contact claim's range is open ("never", "before May 1, 2023") and code
    runs it to the extraction's edge (R5). A range with both ends stated ("from March 10
    until March 12"), a time of day, a written time zone or "first" or "last" contact keeps
    the model's range, read as before (Codex on #169)."""
    if not _OPEN_RANGE_RE.search(bare) or time_mentions(bare) or _NUM_DATE_RE.search(bare):
        return False
    if _EXCEPT_RE.search(bare):
        return False  # "except before March 12": the open side is the one left out (Codex)
    if any(_has_word(bare, w) for w in ("first", "last", "earliest", "latest")):
        return False
    if _OFFSET_EDGE_RE.search(bare):
        return False  # "two days after March 12": an offset code does not read
    dates = list(_DATE_RE.finditer(bare))
    if len(dates) > 1 or (dates and dates[0].group(5)):
        return False
    if dates and not _OPEN_EDGE_BEFORE_RE.search(bare[: dates[0].start()]):
        return False  # "On March 12, 2026, ... never": a stated day, not an open end
    rest = bare[: dates[0].start()] + " " + bare[dates[0].end() :] if dates else bare
    if _YEAR_RE.search(rest) or _OTHER_TIME_RE.search(rest):
        return False  # "During 2025", "in March", "on Mondays": a range code does not keep
    if unread_zone(bare) is not None:
        return False
    return not (dates and _DATE_ZONE_RE.match(bare[dates[0].end() :]))


_PART_DAY_RE = re.compile(
    rf"\b(?P<dir>after|before)\s+{_clock_re('t')}{_zone_opt('z')}", re.IGNORECASE
)


# Words that make a stated day more than that day: "From May 7 onward", "every day after".
_PART_DAY_OPEN_RE = re.compile(
    r"\b(?:from|onwards?|forward|thereafter|beginning|starting|since|until|till|through|thru|"
    r"after|before|prior|during|each|every|daily|nightly|weekly|later|following)\b",
    re.IGNORECASE,
)


# The ties to a defined event code reads (case_events, schema 0.7.0), ending right where the
# event's name starts, with an optional "the": "the day of", "the same day as", "the day
# before", "the day after", "<n> days before", "<n> days after". An allow list: nothing else is
# read ("in the days before", "the night of", "shortly before", "after" with no count).
_EVENT_TIE_RE = re.compile(
    r"(?:(?P<same>(?:on\s+)?the\s+(?:same\s+)?day\s+of|(?:on\s+)?the\s+same\s+day\s+as)"
    r"|(?:on\s+)?the\s+day\s+(?P<dir1>before|after)"
    r"|\b(?P<n>\d{1,2}|[a-z]+(?:-[a-z]+)?)\s+days?\s+(?P<dir2>before|after))"
    r"\s+(?:the\s+)?$",
    re.IGNORECASE,
)
# A word right before a tie that makes it more or less than that one day: "about two days
# after", "within two days after", "at least a day before", "in the two days before", "no later
# than the day after", "never on the day of", "for two days after" (a span ending on that day,
# Codex on #201).
_EVENT_TIE_LEAD_RE = re.compile(
    r"\b(?:for|throughout|across|spanning|lasting|full|straight|consecutive|continuous|"
    r"rest|remaining|both|starting|beginning|commencing|effective|continuing|as|of|ever|"
    r"about|approximately|approx|around|roughly|nearly|almost|some|within|in|by|until|"
    r"till|since|before|after|from|between|through|thru|at|least|most|than|more|less|over|"
    r"under|up|to|the|and|or|during|prior|following|past|first|last|every|each|only|just|"
    r"shortly|soon|late|early|later|earlier|not|never|no|nor|except|other|another|"
    r"same|next|following|preceding|previous|whole|entire|all|any)\s*$",
    re.IGNORECASE,
)
# Words that tie a claim to a part of a day, or to more than one: an event tie is read as a
# whole day only, never widened from these ("the morning after the SEARCH").
_EVENT_PART_RE = re.compile(
    r"\b(?:morning|afternoon|evening|night|nights|overnight|tonight|today|tomorrow|yesterday|"
    r"dawn|dusk|sunrise|sunset|hours?|minutes?|weekend|week|weeks|month|months|days\s+leading|"
    r"leading\s+up|run-up|eve|o'?clock)\b",
    re.IGNORECASE,
)
# A clock time with no a.m. or p.m. ("between 9 and 11 on the day after the RAID", "at nine"):
# _ANY_TIME_RE does not find it, and a whole day would widen it (Codex on #201).
_EVENT_LOOSE_TIME_RE = re.compile(
    r"\b(?:at|about|around|approximately|between|from|until|till|by|before|after)\s+"
    r"(?:\d{1,2}(?::\d{2})?(?!\s*,?\s*(?:19|20)\d\d)(?!\s+days?\b)|(?:one|two|three|four|five|six"
    r"|seven|eight|nine|ten|eleven|twelve)(?!\s+days?\b)(?:\s+(?:thirty|fifteen|forty-five))?)\b",
    re.IGNORECASE,
)
# Words anywhere in the claim that carry its range past one day ("Starting the day after the
# RAID", "the day after the RAID and from then on", "no longer", "again"): a tie is read as a
# whole day only when nothing else in the claim leaves its end open (Codex on #201).
_EVENT_OPEN_RE = re.compile(
    r"\b(?:since|onwards?|forward|thereafter|henceforth|hereafter|afterwards?|subsequently|"
    r"starting|beginning|commencing|continuing|continuously|ongoing|until|till|through|thru|"
    r"throughout|anymore|again|ever|still|longer|on\s+from|from\s+then|from\s+that)\b",
    re.IGNORECASE,
)
# Any zone the text writes, read or not ("in UTC", "Eastern Time", "+03:00"): an event's day is
# read only in the phone's zone, so a claim that names a zone is refused (Codex on #201).
_EVENT_ZONE_RE = re.compile(
    rf"(?:\b{_ZONE}|\b{_CITY}|{_OFFSET_ZONE}|\b{_OTHER_ZONE}|\b{_ZONE_NAME}|\b(?i:utc|gmt|zulu)\b)"
)


def event_windows(text: str, events: list[case_events.CaseEvent]) -> list[StatedWindow] | None:
    """The whole wall-clock days the text ties to defined events, [] when it writes none, or
    None when any doubt: a tie that is not on the allow list (`_EVENT_TIE_RE`), a word before it
    that changes it (`_EVENT_TIE_LEAD_RE`), words after it that leave it open or join a second
    end, an event of more than one day, any time of day, part of a day, weekday or numeric date
    the text writes outside quoted words, a clock time with no a.m. or p.m., or any zone. "Two
    days after the KEDZIE YARD theft" with the theft
    on March 21, 2026 is March 23 from 00:00 to March 24 00:00, wall clock; the filler places
    it in the phone's zone like a date the claim writes. The event's name is matched whole
    (case_events.spans), a name in capitals only where it is written in capitals, so "the day
    after the search" ties nothing to "the SEARCH" and the claim's own date, if any, stands; a
    name written inside quotation marks is not read."""
    plain = _unquoted(_flat(_nfc(text)))
    found = [(ev, s, t) for ev in events for s, t in case_events.spans(ev.name, plain)]
    if not found:
        return []
    if _ANY_TIME_RE.search(plain) or _EVENT_PART_RE.search(plain) or _NUM_DATE_RE.search(plain):
        return None
    if _EVENT_LOOSE_TIME_RE.search(plain) or _EVENT_ZONE_RE.search(plain):
        return None
    if _EVENT_OPEN_RE.search(plain):
        return None
    if any(_has_word(plain.lower(), w) for w in _WEEKDAYS):
        return None
    out: list[StatedWindow] = []
    for ev, s, t in sorted(found, key=lambda x: x[1]):
        tie = _EVENT_TIE_RE.search(plain[:s])
        if tie is None or not ev.one_day or no_such_year(ev.first_day.year):
            return None
        if _EVENT_TIE_LEAD_RE.search(plain[: tie.start()]):
            return None
        if tie.group("n") and _NEXT_TO_A_NUMBER_RE.search(plain[: tie.start("n")]):
            return None  # "Twenty two days after": not "two days after" (Codex on #201)
        tail = plain[t:]
        if _OPEN_TAIL_RE.match(tail) or _JOIN_AHEAD_RE.match(tail):
            return None
        if not re.match(r"\s*(?:$|[,.;:)])", tail):
            # "the SEARCH warrant", "the SEARCH's aftermath", "the SEARCH-related": the name
            # may be part of something else, so the tie ends at punctuation or the text's end
            return None
        if tie.group("same"):
            offset = 0
        elif tie.group("dir1"):
            offset = 1 if tie.group("dir1").lower() == "after" else -1
        else:
            n = _number(tie.group("n"))
            if n is None or not 1 <= n <= 60:
                return None
            offset = n if tie.group("dir2").lower() == "after" else -n
        day = ev.first_day + timedelta(days=offset)
        start = datetime.combine(day, time(0, 0))
        out.append(
            StatedWindow(_nfc(text)[tie.start() : t].strip(), start, start + timedelta(days=1))
        )
    return out


_TIME_THEN_DATE_RE = re.compile(
    rf"\b(?:after|before)\s+{_clock_re('t')}{_zone_opt('z')}\s*,?\s*(?:on\s+)?{_WD_LEAD}"
    rf"(?:{_MONTH_RE})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?:,?\s+\d{{4}}\b)?",
    re.IGNORECASE,
)


def stated_part_day(text: str, context: str = "") -> StatedWindow | None:
    """The part of one stated day an open time leaves, or None (PAST-30 fill c).

    "On May 7, 2023, there was no Wickr contact ... after 10:00 a.m. EDT" is 10:00 a.m. to
    midnight on May 7; "before 9 a.m." is midnight to 9:00 a.m. Only when the text, outside
    quoted words, states exactly one date (one day, with its year in the text or context) and
    exactly one time of day, written right after "after" or "before"; no "about", no numeric
    date, no weekday that is not the date's, no zone code cannot read. Anything else is None."""
    plain = _unquoted(text)
    years = _stated_years(text, context)
    if weekday_mismatch(plain, years) or unread_zone(plain) is not None:
        return None
    if _NUM_DATE_RE.search(text):
        return None
    dates = list(_DATE_RE.finditer(plain))
    times = list(_ANY_TIME_RE.finditer(plain))
    parts = list(_PART_DAY_RE.finditer(plain))
    if len(dates) != 1 or len(times) != 1 or len(parts) != 1:
        return None
    (m,), (t,), (p,) = dates, times, parts
    if not (p.start("th") <= t.start() < p.end()) or m.group(5):
        return None
    if _DATE_ZONE_RE.match(plain[m.end() :]) or _UNREAD_DATE_ZONE_RE.match(plain[m.end() :]):
        return None  # "On May 7, 2023 UTC, ... after 10:00 a.m.": the day's zone (Codex on #169)
    if _OFFSET_EDGE_RE.search(plain):
        return None  # "two hours after 10:00 a.m.": an offset code does not read
    if _PART_DAY_OPEN_RE.search(plain[: p.start()] + " " + plain[p.end() :]):
        return None  # "From May 7, 2023 onward, ... before 9 a.m.": more than one day
    if _EXCEPT_RE.search(plain):
        return None  # "no contact except after 10:00 a.m.": the part is the one left out
    before = plain[max(0, m.start() - 12) : m.start()]
    if any(_has_word(before, w) for w in (*OPEN_START, *OPEN_END)):
        return None
    if re.search(r"\b(?:about|approximately|around|roughly)\s*$", plain[: p.start()], re.I):
        return None
    y = int(m.group(3) or m.group(6) or 0) or (next(iter(years)) if len(years) == 1 else None)
    if y is None:
        return None
    try:
        day = date(y, _MONTHS[m.group(1).lower()], int(m.group(2)))
    except ValueError:
        return None
    tt = _clock(p.group("th"), p.group("tm"), p.group("tap"), p.group("tw"))
    if tt is None or p.group("tw"):
        return None  # "after midnight", "before noon": not read
    at = datetime.combine(day, tt)
    midnight = datetime.combine(day, time(0, 0))
    if p.group("dir").lower() == "after":
        start, end = at, midnight + timedelta(days=1)
    else:
        start, end = midnight, at
    raw = f"{plain[m.start() : m.end()].strip(' ,')}, {p.group(0).strip()}"
    return StatedWindow(raw, start, end, p.group("z"))


# "except after 10:00 a.m.", "other than before 9 a.m.": the stated part is the one the claim
# leaves out, so it is no range to check (Codex on #169).
_EXCEPT_RE = re.compile(
    r"\b(?:except|excepting|other\s+than|apart\s+from|aside\s+from|besides|but|save\s+for|"
    r"unless|outside(?:\s+of)?)\b",
    re.IGNORECASE,
)


_COUNT_NOUNS = r"(?:messages?|imessages?|texts?|calls?|times|emails?|chats?)"  # iMessages: #289
_APPROX = ("about", "approximately", "around", "roughly", "nearly", "almost", "some", "over",
           "more than", "fewer than", "less than", "under")  # fmt: skip


# A count one side made: "sent 10 messages", "13 messages were sent by PETROV", "13 messages
# that PETROV sent", "13 messages went from PETROV to @northstar", "10 messages to X". The count
# check counts both directions between the two parties (checks/count.py), so it would count the
# replies too and fail a true "exactly". Any such word anywhere in the claim refuses the count,
# even one about something else ("After PETROV sent the photo, they exchanged 13 messages"):
# that costs coverage, never a wrong verdict.
_ONE_WAY_RE = re.compile(
    r"\b(?:sent|sends|sending|received|receives|receiving|wrote|writes|written|texted|"
    r"messaged|forwarded|got|went|came|incoming|outgoing|inbound|outbound)\b",
    re.IGNORECASE,
)
# Calls of a length: "two calls, each lasting more than ten minutes" (Codex on #169).
_CALL_LENGTH_RE = re.compile(
    r"\b(?:lasting|lasted|lasts|long|longer|shorter|duration|minutes?|mins?|seconds?|secs?|"
    r"hours?|hrs?)\b",
    re.IGNORECASE,
)
# A kind of call the call log does not record: "video calls", "audio calls" (Codex on #169).
_CALL_KIND_RE = re.compile(r"\b(?:video|videos|audio|voice)\b", re.I)
# "two Telegram calls about narcotics": a call log keeps no subject, so the count check would
# count every call (Codex on #169). "about" is a topic unless a clock time follows it ("at
# about 9 p.m."): `_on_a_subject`.
_CALL_TOPIC_RE = re.compile(
    r"\b(?:regarding|concerning|re:|discuss\w*|related\s+to|relating\s+to|"
    r"in\s+connection\s+with|on\s+the\s+subject|to\s+arrange|to\s+plan|to\s+set\s+up)",
    re.IGNORECASE,
)


def _on_a_subject(words: str) -> bool:
    """True when the words give the calls a subject: a topic word, or "about" with no clock
    time right after it ("about three kilograms" is a subject; Codex on #169)."""
    if _CALL_TOPIC_RE.search(words):
        return True
    return any(
        _ANY_TIME_RE.match(words, a.end()) is None
        for a in re.finditer(r"\babout\s+", words, re.IGNORECASE)
    )


# A call one side placed: "two outgoing calls", "made four calls", "called X" (Codex on #169).
_ONE_WAY_CALL_RE = re.compile(
    r"\b(?:" + _ONE_SIDE_CALL_VERBS + r"|dialed|dialled|dialing|dialling|called|calling|rang)\b",
    re.IGNORECASE,
)
# "sent and received 13 messages": both directions together, as the check counts (Codex on #160).
_BOTH_WAYS_RE = re.compile(
    r"\b(?:sent|received|incoming|outgoing|inbound|outbound)\s+(?:and|or|and/or)\s+"
    r"(?:received|sent|incoming|outgoing|inbound|outbound)\b",
    re.IGNORECASE,
)
# "13 messages to X" or "from X", but not "to and from X" or a range of dates or times ("from
# March 10 to March 31", "from 9 a.m. to noon").
_ONE_WAY_AFTER_RE = re.compile(
    rf"^\s+(?:to|from)\b(?!\s+and\b)(?!\s+(?:(?:{_MONTH_RE})\b|\d|noon\b|midnight\b))",
    re.IGNORECASE,
)


# What a count's number counts: up to two words, then the noun ("13 Signal messages").
_COUNTED_RE = re.compile(rf"\s+(?:[\w-]+\s+){{0,2}}(?P<noun>{_COUNT_NOUNS})\b", re.IGNORECASE)


def stated_call_count(claim: str) -> int | None:
    """The one number of calls the claim states ("had four calls with X", "five Viber calls"),
    or None: no such number, two of them, or one `count_op` would refuse."""
    found = {
        v
        for n in re.finditer(r"(?<![\d.,])\b(?:\d+|[a-z]+(?:-[a-z]+)?)\b(?![.,]\d)", claim, re.I)
        if n.group(0).lower() not in ("a", "an")
        and (v := _number(n.group(0))) is not None
        and counts_calls(claim, v)
    }
    if len(found) != 1:
        return None
    (value,) = found
    try:
        count_op(claim, value)
    except Reject:
        return None
    return value


# "SUBJECT-2 sent SUBJECT-1 exactly three Signal messages", "X sent ten messages to Y": the
# one plain form whose sender code reads (validation ruling R2). The subject follows the
# last comma before "sent"; nothing passive ("were sent by"), no second one-way word.
_SENT_FORM_RE = re.compile(
    r"^(?:.*,\s*)?(?P<subject>[^,;]+?)\s+sent\s+(?P<rest>[^,;]+?)\s*\.?\s*$", re.IGNORECASE
)
_PASSIVE_SENT_RE = re.compile(
    r"\b(?:was|were|been|being|be|is|are|get|got)\s+sent\b|\bsent\s+by\b", re.I
)
# "exchanged Signal messages", "exchanged more than forty iMessages": messages each way (R3).
# Words that limit which messages count by what they say: the count check reads no content.
_MESSAGE_CONTENT_RE = re.compile(
    r"\b(?:mention\w*|contain\w*|saying|stating|referr\w*|that|which|whose|including)\b", re.I
)
# What the clause of an "exchanged" count may hold besides its sides, phone, count and app.
# "each" only in "each other": "two messages each" is a count per side, which the check does
# not compare. "direct" and "DMs" are left out: the count does not tell a direct message from
# a group message (Codex on #172).
_PLAIN_EXCHANGE_WORDS = frozenset(
    "exchanged with the and s on between telephone phone number user username account exactly"
    " at least most only a total of".split()
)
_RECIPROCAL_RE = re.compile(r" (?:each other|one another) ")
_MESSAGE_NOUN_RE = re.compile(r"(?:messages?|texts?|chats?)", re.I)
# A message noun that names its app: plain only when the count keeps to that app, as an app
# word is (Codex on #172).
_APP_NOUNS = {"imessage": "imessage", "imessages": "imessage", "email": "email", "emails": "email"}


def _plain_noun(w: str, apps: set[str]) -> bool:
    """A message noun the count reads: "messages", or "iMessages" when it keeps to iMessage."""
    return bool(_MESSAGE_NOUN_RE.fullmatch(w)) or _APP_NOUNS.get(w) in apps


# A denial anywhere in the claim: "never exchanged", "had not sent" (Codex on #172).
_DENIAL_RE = re.compile(r"\b(?:not|never|no|neither|nor|without|cannot)\b|n['’]t\b", re.I)
# A count per period ("every day", "two per hour") or a bound written as a sign ("<2", "2+",
# "≥2"): neither is one exact count over the window (Codex on #172).
_PER_PERIOD_RE = re.compile(
    r"\b(?:every|daily|nightly|hourly|weekly|monthly|per)\b|\beach\b(?!\s+other\b)"
    r"|\ba\s+(?:day|night|hour|week|month)\b",
    re.I,
)
_BOUND_SIGN_RE = re.compile(r"[<>≤≥≈~]|\d\s*\+(?!\s*\d)")
# What may come before a direction's clause: the date, time and phone the window and scope are
# read from. Any other word ("in Spanish, PETROV sent ...") limits the messages in a way the
# count does not read (Codex on #172).
_PREFIX_WORDS = frozenset(
    "on at the of a and between from through to until beginning starting approximately about"
    " around st nd rd th m p am pm noon midnight morning afternoon evening night edt est cdt cst"
    " mdt mst pdt pst utc gmt z".split()
)
_EXCHANGED_RE = re.compile(
    r"\bexchanged\b(?P<between>[^.;,]*?)\b(?:messages?|texts?|imessages?|chats?|emails?|dms?)\b",
    re.I,
)


# Where a recipient is written: right after "sent" ("sent REYES three messages") or after
# "to" ("sent three messages to REYES").
_RECIPIENT_BEFORE_RE = re.compile(r"(?:^|\bto)\s*(?:the\s+)?$", re.IGNORECASE)
# Where a phone stands as a side of an "exchanged" clause: at its start ("the TARGET PHONE
# exchanged ..."), or after "with" or "and" ("X and the TARGET PHONE exchanged ...").
_PHONE_SIDE_BEFORE_RE = re.compile(r"(?:^|\b(?:with|and))\s*(?:the\s+)?$", re.IGNORECASE)


def _app_words(params: dict[str, Any]) -> set[str]:
    """The words of the apps the assumption keeps: an app written in the claim is plain wording
    only when the count searches that app alone (Codex on #172)."""
    return {
        w for app in params.get("channels", []) if app != CALL_CHANNEL for w in _words(app).split()
    }


def sent_form(claim: str, value: int) -> tuple[str, str] | None:
    """(subject, rest) when the claim counts messages in the plain form "<subject> sent
    <rest>" with the count in <rest> and no other one-way word; else None."""
    words = _plain_bounds(_unquoted(_flat(_nfc(claim))))
    if [w.casefold() for w in _ONE_WAY_RE.findall(words)] != ["sent"]:
        return None
    if _PASSIVE_SENT_RE.search(words) or _BOTH_WAYS_RE.search(words) or _DENIAL_RE.search(words):
        return None
    if _PER_PERIOD_RE.search(words) or _BOUND_SIGN_RE.search(words):
        return None
    m = _SENT_FORM_RE.match(words.strip())
    if m is None:
        return None
    try:
        _, counted = _count_match(m.group("rest"), value)
    except Reject:
        return None
    if re.fullmatch(r"calls?|times", counted.group("noun"), re.I):
        return None
    return m.group("subject"), m.group("rest")


def exchanged(claim: str) -> str | None:
    """The words between "exchanged" and "messages" when the claim says messages went each way
    ("exchanged Signal messages" gives " Signal ") and writes no one-way word; else None."""
    words = _plain_bounds(_unquoted(_flat(_nfc(claim))))
    m = _EXCHANGED_RE.search(words)
    if m is None or _ONE_WAY_RE.search(words) or _DENIAL_RE.search(words):
        return None
    if _PER_PERIOD_RE.search(words) or _BOUND_SIGN_RE.search(words):
        return None
    if _on_a_subject(words) or _MESSAGE_CONTENT_RE.search(words):
        # "exchanged messages about the delivery": the check reads no subject (Codex on #172)
        return None
    return m.group("between")


def _exchange_clause_start(words: str) -> int:
    """Where the clause that says "exchanged ... messages" starts in `words`: just after the
    last comma before it, or 0. Found in the text itself, not in a case-folded copy, whose
    length can differ ("ß" folds to "ss")."""
    m = _EXCHANGED_RE.search(words)
    if m is None:
        raise Reject("the claim's exchange could not be placed")
    return words.rfind(",", 0, m.start()) + 1


def states_a_count(claim: str) -> bool:
    """True when the claim writes any number as a count of records ("three messages", "13
    calls"), whatever its value."""
    words = _unquoted(_flat(_nfc(claim)))
    for n in re.finditer(r"(?<![\d.,])\b(?:\d+|[a-z]+(?:-[a-z]+)?)\b(?![.,]\d)", words, re.I):
        if n.group(0).lower() not in ("a", "an") and _number(n.group(0)) is not None:
            if _COUNTED_RE.match(words, n.end()):
                return True
    return False


def counts_calls(claim: str, value: int) -> bool:
    """True when the claim's count of `value` counts calls ("had four calls with X")."""
    try:
        _, m = _count_match(claim, value)
    except Reject:
        return False
    return bool(re.fullmatch(r"calls?", m.group("noun"), re.I))


def _count_match(claim: str, value: int) -> tuple[int, re.Match[str]]:
    # The number in figures or in words ("13 messages", "thirteen messages"), never "a", and
    # never one part of a longer number: "twenty one", "one hundred" and "1,000" are read as
    # no count, not as 20, 1 or 1 (Codex on #164).
    found: list[tuple[int, re.Match[str]]] = []
    for n in re.finditer(r"(?<![\d.,])\b(?:\d+|[a-z]+(?:-[a-z]+)?)\b(?![.,]\d)", claim, re.I):
        if n.group(0).lower() in ("a", "an") or _number(n.group(0)) != value:
            continue
        if _NEXT_TO_A_NUMBER_RE.search(claim[: n.start()]) or _NUMBER_GOES_ON_RE.match(
            claim, n.end()
        ):
            continue
        m = _COUNTED_RE.match(claim, n.end())
        if m is not None:
            found.append((n.start(), m))
    if not found:
        raise Reject(f"{value} is not written in the claim as a number of messages or calls")
    if len({bool(re.fullmatch(r"calls?", m.group("noun"), re.I)) for _, m in found}) > 1:
        # "two Telegram calls and two Telegram messages": the value alone does not say which
        # count is meant (Codex on #169)
        raise Reject(f"{value} counts both calls and other records in the claim")
    return found[0]


def count_op(claim: str, value: int, *, one_way: bool = False) -> Literal["eq", "ge", "le"]:
    """How the claim compares its count, read from its words. Raises Reject when the number
    is not a count of records in the claim, the claim's comparison cannot be stated exactly
    ("about 13", "more than 13"), or the count is one the count check cannot make: "times",
    or records one side sent or received (it counts both directions). Calls are counted
    (validation fill f); the caller puts 'call' among the channels (`counts_calls`). With
    `one_way` the caller has read which side sent the messages (`sent_form`, ruling R2), so
    one-way words do not refuse."""
    claim = _plain_bounds(claim)
    at, m = _count_match(claim, value)
    if re.fullmatch(r"times", m.group("noun"), re.I):
        raise Reject("the claim counts times; the count check counts messages or calls")
    words = _BOTH_WAYS_RE.sub(" ", _unquoted(_flat(claim)))
    if re.fullmatch(r"calls?", m.group("noun"), re.I) and _ONE_WAY_CALL_RE.search(words):
        raise Reject("the claim counts calls one side made; the count check counts both directions")
    if re.fullmatch(r"calls?", m.group("noun"), re.I) and _CALL_LENGTH_RE.search(words):
        raise Reject("the claim counts calls of a length; the count check counts every call")
    if re.fullmatch(r"calls?", m.group("noun"), re.I) and _CALL_KIND_RE.search(words):
        # "two Telegram video calls": a call log keeps no video or audio kind (Codex on #169)
        raise Reject("the claim counts one kind of call; the count check counts every call")
    if re.fullmatch(r"calls?", m.group("noun"), re.I) and _on_a_subject(words):
        raise Reject("the claim counts calls on a subject; a call log keeps no subject")
    if not one_way and (_ONE_WAY_RE.search(words) or _ONE_WAY_AFTER_RE.match(claim[m.end() :])):
        raise Reject(
            "the claim counts messages one side sent or received; the count check counts both"
            " directions"
        )
    start = max(claim.rfind(c, 0, at) for c in ".;")
    ends = [i for c in ".;" if (i := claim.find(c, m.end())) >= 0]
    # a name in quotes ("No Limit") denies nothing
    if _COUNT_DENIED_RE.search(_unquoted(claim)[start + 1 : min(ends, default=len(claim))]):
        # "did not have five calls", "never exchanged 13 messages": no count is stated
        raise Reject("the claim denies its count; the count check tests a count that is stated")
    if _COUNT_RANGE_BEFORE_RE.search(claim[:at]):
        raise Reject("the claim's count is a range; it cannot be checked exactly")  # "3 or 4"
    before = claim[max(0, at - 24) : at].lower()
    between = claim[m.start() : m.start("noun")]  # "five or more calls"
    after = claim[m.end() : m.end() + 24]
    if any(_has_word(before, w) for w in _APPROX_COUNT) or _ABOUT_SIGN_RE.search(claim[:at]):
        raise Reject("the claim's count is approximate or strict; it cannot be checked exactly")
    said: set[Literal["ge", "le"]] = set()
    if _has_word(before, "at least"):
        said.add("ge")
    if _has_word(before, "at most"):
        said.add("le")
    for words_after in (between, after):
        if _OR_MORE_RE.match(words_after):
            said.add("ge")
        elif _OR_FEWER_RE.match(words_after):
            said.add("le")
        elif _OR_SO_RE.match(words_after) or (
            # "five to six calls", and never "five calls to 212-555-0199"
            words_after is between and _TO_A_NUMBER_RE.match(words_after)
        ):
            raise Reject("the claim's count is approximate or strict; it cannot be checked exactly")
    if _PART_OF_A_COUNT_RE.search(_OR_MORE_RE.sub("", between)) or _BESIDE_OTHERS_RE.search(before):
        # "13 more messages", "two of the calls": beside others the claim does not count
        raise Reject("the claim counts some of the messages or calls, not all of them")
    if len(said) > 1:
        raise Reject("the claim gives its count two bounds")
    return said.pop() if said else "eq"


_NUMBER_WORDS = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen twenty".split()
    )
} | {"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_UNITS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600}
_ABOUT = ("about", "approximately", "around", "roughly", "some", "close to", "near")
_ABOVE = ("over", "more than", "longer than", "above", "upwards of", "upward of", "in excess of",
          "exceeding")  # fmt: skip
_BELOW = ("under", "less than", "shorter than", "below")
# Words before a bound that put the length near the number ("just over", "a bit less than") or
# far from it ("well over"). A near one has a far end; a far one is read as the plain bound.
# Neither passes a claim on its own: code cannot judge the word, so it stays for the examiner
# (`_judged_leads`).
_NEAR_WORDS = ("just", "only just", "a little", "little", "a bit", "slightly", "barely",
               "marginally", "a touch", "a hair")  # fmt: skip
_FAR_WORDS = ("well", "far", "much", "way", "considerably", "significantly", "substantially")
# What a word before a stated call length makes of it. A bound reads as an open range, up to
# LONGEST_CALL_S above or from 1 second below (a call that lasted 0 seconds never connected).
_LENGTH_LEADS = {
    **dict.fromkeys(_ABOUT, "about"),
    **dict.fromkeys((*_ABOVE, *(f"{w} {b}" for w in _FAR_WORDS for b in _ABOVE)), "over"),
    **dict.fromkeys((*_BELOW, *(f"{w} {b}" for w in _FAR_WORDS for b in _BELOW)), "under"),
    **dict.fromkeys((f"{w} {b}" for w in _NEAR_WORDS for b in _ABOVE), "just over"),
    **dict.fromkeys((f"{w} {b}" for w in _NEAR_WORDS for b in _BELOW), "just under"),
    **dict.fromkeys(
        (
            "nearly",
            "almost",
            "not quite",
            "shy of",
            "short of",
            "just shy of",
            "just short of",
            "a little shy of",
            "a little short of",
        ),
        "just under",
    ),
    **dict.fromkeys(("at least", "no less than", "no shorter than"), "at least"),
    **dict.fromkeys(("at most", "no more than", "no longer than", "up to"), "at most"),
}
_JUDGED_LEADS = (
    frozenset(_LENGTH_LEADS)
    - {*_ABOUT, *_ABOVE, *_BELOW}
    - {w for w, kind in _LENGTH_LEADS.items() if kind in ("at least", "at most")}
)
# "just over ten seconds" reaches at least this far past the number: a 13 s call does not contradict
NEAR_FAR_S = 10
LONGEST_CALL_S = 86_400  # the open end of "more than" and "at least": one day
_LEAD_ALT = "|".join(w.replace(" ", r"\s+") for w in sorted(_LENGTH_LEADS, key=len, reverse=True))
_LENGTH_LEAD_RE = re.compile(rf"^(?P<lead>{_LEAD_ALT})\s+(?P<rest>.+)$", re.IGNORECASE)
_LEAD_BEFORE_RE = re.compile(rf"\b(?P<lead>{_LEAD_ALT})\s+$", re.IGNORECASE)
# a word that turns a bound round: "not more than", "never lasted over", "wasn't under",
# "cannot have lasted over" (apostrophes are made plain first)
_NEGATED_RE = re.compile(r"(?:\b(?:not|never|cannot)|n't)(?:\s+[\w'-]+){0,3}\s+$", re.IGNORECASE)
# a bound written after the length: "two minutes or less", "or more", "or so", "plus"
_BOUND_AFTER_RE = re.compile(
    r"^\s*,?\s*(?:(?:or|and)\s+(?:less|more|longer|shorter|under|over|fewer|greater|above|"
    r"below|up|so|thereabouts)\b|plus\b|\+)",
    re.IGNORECASE,
)
_UNIT = r"(?:second|sec|minute|min|hour|hr)s?\.?"
_NUM = r"\d+|an?|[a-z]+(?:[-\s][a-z]+)?"
# The claim's length goes on past the model's words, or starts before them: "more than a
# minute" of "more than a minute and a half", "30 seconds" of "two minutes and 30 seconds".
# Read alone, the part would be another length (Codex on #153).
_NUMBER_WORD = "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True))
# The word right before a call word that reads it as the noun (`calls_alone`): a determiner or
# a number in figures or in any word a count reads ("thirteen calls"). Never the claim's start:
# a first word "Call" may be an imperative verb (CodeRabbit on #287).
_CALL_NOUN_BEFORE_RE = re.compile(
    r"\b(?:no|any|a|an|the|of|several|many|few|fewer|more|than|single|those|these|its|his|"
    rf"her|their|\d+|{_NUMBER_WORD})\s+$",
    re.IGNORECASE,
)
_LENGTH_GOES_ON_RE = re.compile(
    rf"^\s*,?\s*(?:and\s+)?(?:a\s+half\b|(?:\d+|(?:{_NUMBER_WORD})(?:[-\s](?:{_NUMBER_WORD}))?)"
    rf"\s+{_UNIT}(?!\w))",
    re.IGNORECASE,
)
# "between one and two minutes", "two to three minutes", "one or two minutes": one end of a range
_RANGE_BEFORE_RE = re.compile(
    rf"(?<![\w-])(?:\d+|an?|{_NUMBER_WORD})\s*(?:to|or|and|through|[-\u2013\u2014])\s*$|"
    r"\bbetween\s+$",
    re.IGNORECASE,
)
# a word no closed list reads as a bound: read without it, the length would be exact
_HEDGE_BEFORE_RE = re.compile(
    rf"\b(?:barely|hardly|scarcely|virtually|practically|maybe|perhaps|possibly|probably|beyond|"
    rf"past|within|inside|(?:{_LEAD_ALT})\s+(?:exactly|precisely|a\s+full))\s+$",
    re.IGNORECASE,
)
_LENGTH_GOES_BEFORE_RE = re.compile(rf"(?<!\w){_UNIT}\s*,?\s*(?:and\s+)?$", re.IGNORECASE)
# A number word right before or after a count's number: the number goes on ("twenty one").
_MORE_NUMBER = r"hundred|thousand|million|dozen|score"
_NEXT_TO_A_NUMBER_RE = re.compile(
    rf"(?<![\w-])(?:\d+|{_NUMBER_WORD}|{_MORE_NUMBER})[\s-]+(?:and\s+)?$", re.IGNORECASE
)
_NUMBER_GOES_ON_RE = re.compile(
    rf"[\s-]+(?:and\s+)?(?:\d+|{_NUMBER_WORD}|{_MORE_NUMBER})(?![\w-])", re.IGNORECASE
)
# Another way to write "at least" or "at most" before a count's number: "no fewer than two
# calls", "up to five calls" (filler 44).
_COUNT_AHEAD = rf"(?=\s+(?:a\s+total\s+of\s+)?(?:\d|(?:{_NUMBER_WORD})\b))"
_AT_LEAST_RE = re.compile(
    rf"\b(?:(?:no|not)\s+(?:fewer|less)\s+than|a\s+minimum\s+of|at\s+(?:a|the)\s+minimum,?){_COUNT_AHEAD}",
    re.IGNORECASE,
)
_AT_MOST_RE = re.compile(
    rf"\b(?:(?:no|not)\s+more\s+than|a\s+maximum\s+of|at\s+(?:a|the)\s+maximum,?|up\s+to){_COUNT_AHEAD}",
    re.IGNORECASE,
)
# "three or four calls", "3-4 calls", "3 to 4 calls": the number is one end of a range.
_COUNT_RANGE_BEFORE_RE = re.compile(
    rf"(?<![\w.,-])(?:\d+|{_NUMBER_WORD})\s*(?:\b(?:or|to)\b|[-\u2013\u2014/])\s*$", re.IGNORECASE
)
_OR_MORE_RE = re.compile(
    r"^\s*[,(]?\s*(?:or\s+(?:more|greater)|at\s+least|at\s+(?:a|the)\s+minimum)\b", re.IGNORECASE
)
_OR_FEWER_RE = re.compile(
    r"^\s*[,(]?\s*(?:or\s+(?:fewer|less)|at\s+(?:the\s+)?most|at\s+(?:a|the)\s+maximum)\b",
    re.IGNORECASE,
)
# "five or so calls", "five calls or thereabouts", "five or six calls", "five calls, maybe more"
_OR_SO_RE = re.compile(
    rf"^\s*[,(]?\s*(?:or\s+(?:so|thereabouts|\d|(?:{_NUMBER_WORD})\b)|plus\b|maybe\b|"
    r"perhaps\b|possibly\b|give\s+or\s+take\b|approximately\b|roughly\b)",
    re.IGNORECASE,
)
_TO_A_NUMBER_RE = re.compile(rf"^\s*to\s+(?:\d|(?:{_NUMBER_WORD})\b)", re.IGNORECASE)
_ABOUT_SIGN_RE = re.compile(r"[~<>\u2264\u2265\u2248]\s*$")
_PART_OF_A_COUNT_RE = re.compile(r"\b(?:more|other|further|additional|extra|of)\b", re.IGNORECASE)
_BESIDE_OTHERS_RE = re.compile(  # and not the "each other" and "one another" of two sides
    r"(?<!\beach\s)(?<!\bone\s)\b(?:another|other|further|additional|extra)\s+$", re.IGNORECASE
)
_APPROX_COUNT = (*_APPROX, *_ABOUT, *_ABOVE, *_BELOW, *_NEAR_WORDS[2:], "approx", "circa",
                 "as many as", "as few as", "just over", "just under", "just short of", "shy of",
                 "short of", "beyond", "past", "probably", "possibly", "perhaps", "maybe",
                 "an estimated", "estimated", "an average of", "not quite")  # fmt: skip
# Words that deny the count beside them, once "no more than five" is read as "at most five".
_COUNT_DENIED_RE = re.compile(
    r"\b(?:not|never|no|neither|nor|without|cannot|(?:failed|refused|declined)\s+to)\b|n['\u2019]t\b",
    re.IGNORECASE,
)


def _plain_bounds(text: str) -> str:
    """The text with each other way to write a count's bound as "at least" or "at most"."""
    return _AT_MOST_RE.sub("at most", _AT_LEAST_RE.sub("at least", text))


# One part of a length, with the precision its words state: "two minutes" to the minute,
# "a minute and a half" or "half an hour" to the half.
_HALF_PARTS = (
    re.compile(rf"(?P<n>{_NUM})\s+and\s+a\s+half\s+(?P<u>{_UNIT})", re.IGNORECASE),
    re.compile(rf"(?P<n>{_NUM})\s+(?P<u>{_UNIT})\s+and\s+a\s+half", re.IGNORECASE),
    re.compile(rf"(?:a\s+)?half(?:\s+an?)?[\s-]+(?P<u>{_UNIT})", re.IGNORECASE),
)
_PART_RE = re.compile(rf"(?P<n>{_NUM})\s+(?P<u>{_UNIT})", re.IGNORECASE)
# two parts: "two minutes and 30 seconds", "1 minute, 30 seconds"
_TWO_PARTS_RE = re.compile(rf"(?P<a>.+?{_UNIT})\s*,?\s*(?:and\s+)?(?P<b>.+)", re.IGNORECASE)


def _number(words: str) -> int | None:
    w = words.lower()
    if w.isdigit():
        return int(w)
    if w in ("a", "an"):
        return 1
    if w in _NUMBER_WORDS:
        return _NUMBER_WORDS[w]
    tens, _, ones = w.replace("-", " ").partition(" ")  # "forty-five", "twenty two"
    if tens in _NUMBER_WORDS and _NUMBER_WORDS[tens] >= 20 and _NUMBER_WORDS[tens] % 10 == 0:
        if ones in _NUMBER_WORDS and 1 <= _NUMBER_WORDS[ones] <= 9:
            return _NUMBER_WORDS[tens] + _NUMBER_WORDS[ones]
    return None


def _unit(words: str) -> int:
    return _UNITS[words.lower().rstrip(".").removesuffix("s")]


def _length(words: str) -> tuple[int, int]:
    """Seconds a plain stated length is, and the precision its words state it to: a length in
    hours or halves of one to the minute, as one in minutes is (`_a_little_longer`). Raises Reject
    when the words are not one."""
    for i, half in enumerate(_HALF_PARTS):
        m = half.fullmatch(words)
        if m is not None:
            unit = _unit(m.group("u"))
            if unit == 1:  # "ten and a half seconds": records count whole seconds (Codex on #153)
                raise Reject(f"the duration {words!r} is in half seconds")
            if unit == 60 and i == 2:  # "half a minute": no reader takes it to the second
                raise Reject(f"code does not read how long {words!r} may be")
            n = 0 if i == 2 else _number(m.group("n"))
            if n is None:
                raise Reject(f"cannot read the number in {words!r}")
            return n * unit + unit // 2, min(unit // 2, 60)
    m = _PART_RE.fullmatch(words)
    if m is not None:
        n = _number(m.group("n"))
        if n is None:
            raise Reject(f"cannot read the number in {words!r}")
        unit = _unit(m.group("u"))
        return n * unit, min(unit, 60)
    m = _TWO_PARTS_RE.fullmatch(words)
    if m is not None:
        a, b = _PART_RE.fullmatch(m.group("a")), _PART_RE.fullmatch(m.group("b"))
        if a is not None and b is not None:
            na, nb = _number(a.group("n")), _number(b.group("n"))
            ua, ub = _unit(a.group("u")), _unit(b.group("u"))
            if na is not None and nb is not None and ub < ua and nb * ub < ua:
                return na * ua + nb * ub, ub
    raise Reject(f"cannot read the duration {words!r}")


def _judged_leads(text: str, spans: Iterable[tuple[int, int]]) -> list[str]:
    """The words right before a tested length that only an examiner can judge: "just over",
    "nearly", "well under"."""
    out = []
    for start, _ in spans:
        m = _LEAD_BEFORE_RE.search(text[:start])
        lead = " ".join(m.group("lead").lower().split()) if m else ""
        if lead in _JUDGED_LEADS and lead not in out:
            out.append(lead)
    return out


def _plain_apostrophes(words: str) -> str:
    return words.replace("\u2019", "'").replace("\u2018", "'").replace("\u02bc", "'")


def duration_range(as_written: str, claim: str = "", *, the_calls: bool = True) -> tuple[int, int]:
    """Seconds a stated call length allows, read from its words by code.

    - "two minutes" is 120 to 179, to the precision the words state; "a minute and a half" is
      90 to 119; "two minutes and 30 seconds" is 150. "Half an hour" is 1800 to 1859 and "two
      hours" 7200 to 7259: to the minute too (filler 45). A call a little longer than such a
      length is the expert's (`_a_little_longer`).
    - "about two minutes" (or "approximately", "around", ...) is 90 to 150 (25% either side).
    - A word near the number has a far end on its own side (25%, at least 10 seconds) and a small
      allowance on the number's other side (5%, at least 5 seconds), since a call outside the
      range contradicts the claim: "just over ten minutes" (or "a little more than", "slightly
      over", ...) is 570 to 750 seconds, "just under ten minutes" (or "nearly", "almost", ...)
      450 to 630. Above a length in minutes the far end is never before the end of the minute
      stated: "just over a minute" is 55 to 119, since "a minute" is 60 to 119. Whether a call
      that fits is "just"
      over is for the examiner: the word keeps a core event (`_judged_leads`).
    - A bound is an open range: "more than a minute and a half" is 91 seconds to a day,
      "at least two minutes" 120 to a day, "under two minutes" 1 to 119, "at most two minutes"
      1 to 120. "Well over" and "well under" read as the plain bound: a call on the wrong side
      of it is not the claim's, and one just past it is for the examiner.
    - The claim's own words before the length count, whole: in "lasting more than two
      minutes", the words "two minutes" are read as "more than two minutes", and in "no more
      than two minutes" the words "more than two minutes" are read as "no more than".
    - Refused: a bound the claim turns round ("not more than", "never over", "wasn't under";
      "no more than" is read as "at most"), a bound written after the length ("two minutes
      or less", "or more", "or so", "plus"), in the model's words or the claim's, and words
      that are only part of the claim's length ("a minute" of "a minute and a half").
    """
    words = " ".join(_plain_apostrophes(as_written).split())
    m = _LENGTH_LEAD_RE.match(words)
    lead, rest = (m.group("lead"), m.group("rest")) if m else (None, words)
    if claim:
        text, leads = " ".join(_plain_apostrophes(claim).split()), set()
        unread: str | None = None
        # Found case-insensitively in the text itself: a lower-cased copy can be longer
        # ("İ" is two characters lower-cased), and its index would point elsewhere.
        at = re.compile(re.escape(words), re.I)
        found = at.search(text)
        i = found.start() if found else -1
        while i >= 0:
            # the claim's whole lead before the length, which holds the model's lead if any
            head = text[: i + len(words) - len(rest)]
            if _LENGTH_GOES_ON_RE.match(text[i + len(words) :]) or _LENGTH_GOES_BEFORE_RE.search(
                head
            ):
                raise Reject(f"the claim's length goes on past the words {as_written!r}")
            before = _LEAD_BEFORE_RE.search(head)
            if before is not None:
                head = head[: before.start()]
                if _LEAD_BEFORE_RE.search(head):  # "at least just over", "almost exactly"
                    raise Reject(f"the claim writes two bounds before the duration {as_written!r}")
            elif _HEDGE_BEFORE_RE.search(head):
                raise Reject(f"code does not read the word before the duration {as_written!r}")
            if _RANGE_BEFORE_RE.search(head):
                raise Reject(f"the duration {as_written!r} is one end of a range in the claim")
            if _NEGATED_RE.search(head):
                raise Reject(
                    f"the claim writes 'not' or 'never' before the duration {as_written!r}"
                )
            if _BOUND_AFTER_RE.match(text[i + len(words) :]):
                raise Reject(f"the claim writes a bound after the duration {as_written!r}")
            unread = (
                unread
                or touching_words.before_a_length(head)
                or touching_words.after_a_length(text[i + len(words) :])
                or (
                    the_calls
                    and own_length.another_length(
                        _unquoted(text),
                        len(re.sub(r"\b(?:exactly|a\s+full)\s*$", "", head, flags=re.IGNORECASE)),
                        i + len(words),
                        text,
                    )
                )
                or None
            )
            leads.add(" ".join(before.group("lead").lower().split()) if before else None)
            found = at.search(text, i + 1)
            i = found.start() if found else -1
        if len(leads) > 1:
            raise Reject(
                f"the claim writes {as_written!r} more than once, with other words before it"
            )
        # the short lists last: any other word beside the length is one code does not read
        if unread is not None:
            raise Reject(f"code does not read {unread!r} beside the duration {as_written!r}")
        if leads:
            lead = leads.pop()
    v, step = _length(rest)
    kind = _LENGTH_LEADS[" ".join(lead.lower().split())] if lead else None
    none = Reject(f"the duration {as_written!r} is not a call length")
    if v < 1 or v > LONGEST_CALL_S:
        raise none
    if kind in ("over", "just over") and v == LONGEST_CALL_S:
        raise none
    if kind in ("under", "just under") and v < 2:
        raise none
    if kind == "about":
        return round(v * 0.75), round(v * 1.25)
    slack = max(5, round(v * 0.05))
    if kind == "just over":
        far = max(v + NEAR_FAR_S, round(v * 1.25), v + min(step, 60) - 1)
        return max(1, v - slack), min(far, LONGEST_CALL_S)
    if kind == "just under":
        return max(1, min(round(v * 0.75), v - NEAR_FAR_S)), min(v + slack, LONGEST_CALL_S)
    if kind == "over":
        return v + 1, LONGEST_CALL_S
    if kind == "at least":
        return v, LONGEST_CALL_S
    if kind == "under":
        return 1, v - 1
    if kind == "at most":
        return 1, v
    return v, v + step - 1


# A message quoted after a verb of saying: 'PETROV texted REYES: "its done"'. A quoted contact
# name ('saved as "Marc Garage"') is not a message.
_QUOTED_MESSAGE = re.compile(
    r"\b(?:wrote|texted|told|sent|said|messaged|replied|asked|posted)\b[^\"“]{0,60}[\"“]",
    re.IGNORECASE,
)

# A party written as the one a message went to: "wrote to the Discord user 'X'", "iMessage to
# (919) 888-7386", "told REYES", "texted REYES". Up to three words may stand between the word
# and the party ("to the Discord user"), but none of _NOT_BETWEEN ("to the group from PETROV":
# PETROV sent it), and an opening quote may lead a quoted name. "According to X" is a source.
# Words that end the recipient's phrase: "from" or "by" name the sender, and a joining word or
# a verb starts a new clause ("REYES texted back after PETROV wrote": PETROV is the writer).
_NOT_BETWEEN = (
    r"from|by|after|before|when|while|once|and|or|then|but|as|because|since|until|who|which|"
    r"that|back|wrote|writes|texted|texts|sent|sends|messaged|told|replied|said|asked|posted"
)
# "PETROV texted REYES, who replied 'ok'": a relative clause right after the party makes it the
# writer after all (Codex on #160).
_WHO_WROTE_RE = re.compile(
    r"^[\"”’']?\s*,?\s*who\s+(?:[\w-]+\s+)?(?:replied|wrote|texted|answered|responded|said|"
    r"sent|messaged|asked|posted|typed|emailed)\b",
    re.IGNORECASE,
)
_ADDRESSED_RE = re.compile(
    r"(?<!according )\b(?:to|with|told|texted|messaged|emailed|called)\s+"
    rf"(?:(?!(?:{_NOT_BETWEEN})\b)[\w-]+\s+){{0,3}}?[\"“‘']?$",
    re.IGNORECASE,
)

# A party right after an act the grammar lists ("DIAZ sent REYES a message", "asked REYES",
# "answered both ORLOV and REYES") is the one it was done to, whichever act it is.
_ACT_WORDS = "|".join(re.escape(w) for w in sorted(plain_sentence.DONE_TO, key=len, reverse=True))
_A_NAME = r"(?:@[\w.-]+|[A-Z][\w'.-]*(?:\s+[A-Z][\w'.-]*){0,3})"
_DONE_TO_RE = re.compile(
    rf"(?<![\w-])(?i:(?P<act>{_ACT_WORDS})|(?<!according )to|with)\s+"
    r"(?i:(?:back|also|then|briefly|directly|both|either)\s+){0,2}"
    rf"(?:{_A_NAME}(?:\s*,\s*{_A_NAME})*\s*,?\s+(?:and|or)\s+)?"
    rf"(?i:(?:the|his|her|their|a|an|co-?defendant)\s+(?:(?!(?:{_NOT_BETWEEN})\b)[\w-]+\s+){{0,2}})?"
    r"[\"“‘']?$"
)
# "DIAZ said REYES wrote (quote)", "when DIAZ asked REYES wrote": the party did the next act
_THEN_WROTE_RE = re.compile(
    rf"[\"”’']?\s+(?:(?:had|has|have|also|later)\s+)?(?:{_ACT_WORDS}|typed|posted|stated)\b",
    re.IGNORECASE,
)
# "REYES was sent (quote) by DIAZ", "REYES received (quote)": done to REYES, unless REYES then acts
# ("REYES was asked by DIAZ and wrote (quote)"). "Was said to" is no such act.
_WAS_DONE_TO_RE = re.compile(
    rf"[\"”’']?\s+(?:(?:was|were|is|has\s+been|had\s+been)\s+(?:(?:also|then|later)\s+)?"
    rf"(?!said\b)(?:{_ACT_WORDS})|(?:also\s+|then\s+|later\s+)?(?:received|got))\b",
    re.IGNORECASE,
)
_ACTED_RE = re.compile(rf"\b(?:{_ACT_WORDS}|typed|posted|stated)\b", re.IGNORECASE)

# "DIAZ answered REYES's 'here yet?' message": the message is REYES's. Not "sent REYES's phone"
_THEIR_WORDS_RE = re.compile(
    r"[\"”]?(?:['’]s|(?<=s)['’](?!\w))(?!\s+(?:[\w-]+\s+)?(?:phone|cell|number|account|user|handle)\b)",
    re.IGNORECASE,
)


def _done_to(text: str, start: int, end: int, quoted: str = "") -> bool:
    """True when the words at `start` to `end` name the one an act was done to. '(quote), asked
    REYES' is the other way round: right after the quoted message, the act is REYES's own."""
    if was := _WAS_DONE_TO_RE.match(text, end):
        quotes = (q.start() for q in _QUOTE_SPAN_RE.finditer(text, was.end()))
        return not _ACTED_RE.search(text, was.end(), next(quotes, len(text)))
    m = _DONE_TO_RE.search(text[:start])
    if m is None or _THEN_WROTE_RE.match(text, end) or _THEIR_WORDS_RE.match(text, end):
        return False
    before = re.sub(r"[\s,]*(?:\b(?:also|later|then)\s*)?$", "", text[: m.start()])
    said = next((q for q in _QUOTE_SPAN_RE.finditer(text) if q.end() == len(before)), None)
    return m["act"] is None or said is None or quoted not in said.group(0)


_QUOTE_MARKS = "\"“”‘’'"


def only_addressed(value: str, text: str, quoted: str | None) -> bool:
    """True when every place the claim writes this party is as the one written to, so it
    cannot be the sender of the quoted message. Words inside the quoted message itself are
    words, not a party, and are skipped; a quoted name ('the user "DFIR Two"') is read from
    what leads its opening quote. A party the claim does not write is not judged here."""
    v, t = _flat(_nfc(value.strip())), _flat(_nfc(text))
    if not v:
        return False
    q = _flat(_nfc(quoted.strip())) if quoted else ""
    spans = [(m.start(), m.end()) for m in _QUOTE_SPAN_RE.finditer(t)]
    places: list[int] = []
    at = t.find(v)
    while at >= 0:
        span = next(((s, e) for s, e in spans if s <= at < e), None)
        if span is None:
            places.append(at)
        elif not (q and q in t[span[0] : span[1]]):
            places.append(span[0])
        at = t.find(v, at + 1)
    return bool(places) and all(
        (_ADDRESSED_RE.search(t[:p]) or _done_to(t, p, p + len(v), q))
        and not _WHO_WROTE_RE.match(t[p + len(v) :])
        for p in places
    )


# The writer of a quoted message, as the claim names it: 'PETROV wrote', 'Daniel Petrov texted
# REYES'. One to three capitalised words right before a verb of writing.
_WRITER_VERBS = r"wrote|texted|messaged|sent|told|replied|emailed|asked|posted"
_WRITER_RE = re.compile(
    r"(?<![\w@])([A-Z][\w'.-]*(?:\s+[A-Z][\w'.-]*){0,2})\s+"
    rf"(?i:(?:{_WRITER_VERBS}))\b"
)
# Any verb that can introduce a quote. The one nearest before the quote governs it: in
# 'PETROV wrote a report quoting REYES: "ok"' it is "quoting", so PETROV is not the writer.
_QUOTING_RE = re.compile(
    rf"(?<!@)\b(?:{_WRITER_VERBS}|said|says|asked|posted|quoted|quoting|quotes|forwarded|forwarding|"
    r"stated|states|stating|saying|according|reads|read|answered|answers|answering|responded|"
    r"responds|responding|replies|replying|writes|writing|texts|texting|sends|sending|tells|"
    r"telling|typed|types|typing)\b",
    re.IGNORECASE,
)
QUOTE_REACH = 80  # characters from the writer's verb to the quote
_JOINS_WORDS = (
    r"(?:and|but|or|then|as|while|when|whereas|although|though|because|since|until|after|"
    r"before|so)"
)
# "two texts", "the answers": a quote word that can be a noun is no verb when it is the direct
# object of the verb before it (below), and only when nothing but punctuation follows it up to
# the quote. Only such words: "the
# quoted statement" still governs the quote, and so does a noun phrase that says whose words
# they are ("two quotes attributed to REYES: 'ok'"). A possessive ("her replies") may name
# someone else's words, so the noun then stays and names no writer.
_NOUN_FORMS = frozenset({"texts", "replies", "answers", "types", "quotes", "reads"})
# What may stand between the verb before a noun or participle and that word for the verb to
# keep the quote: only the recipient, named ("REYES", "REYES and SMITH", "Dr. Reyes", "@x").
# Anything else ("a report listing the replies", "about all the replies", "REYES while SMITH,
# replying") may make the words someone else's, so the word governs and names no writer.
_RECIPIENT = r"(?:@[\w.-]+|[A-Z][\w'.-]*)(?:\s+(?:and\s+)?(?:@[\w.-]+|[A-Z][\w'.-]*)){0,3}"
_DETERMINERS = (
    r"(?:a|an|the|these|those|some|several|two|three|four|five|six|seven|eight|nine|ten|\d+)"
)
_DIRECT_OBJECT = re.compile(
    rf"^\s+(?:(?-i:{_RECIPIENT})\s+)?(?:{_DETERMINERS}\s+){{1,2}}$", re.IGNORECASE
)
_SAME_CLAUSE = re.compile(rf"^\s+(?-i:{_RECIPIENT})\s*(?:,|\s(?:and|then))\s*$", re.IGNORECASE)
# 'PETROV texted REYES, writing "ok"': a participle right after the recipient and a comma (or
# "and", "then") has the same subject as the verb before it, so it does not govern the quote.
# Not when a new subject follows the quote ("..., replying 'ok', SMITH left"): that subject may
# be the one replying.
_SAME_SUBJECT_FORMS = frozenset(
    {
        "writing",
        "texting",
        "sending",
        "typing",
        "telling",
        "saying",
        "stating",
        "replying",
        "answering",
        "responding",
    }
)
# The participle's quote must end the sentence: in "saying 'ok' was what SMITH had written"
# the quote is the subject of what follows, and in "replying 'ok', an annoyed SMITH left" the
# one replying may be SMITH, so the words may be someone else's.
_QUOTE_ENDS_CLAUSE = re.compile(r"^[^\w]*$|^[^\w]*?[.!?](?:\s|$)")
_SUBJECT_AFTER = re.compile(
    r"^[^\w,]*,\s*(?:(?:he|she|they|it|we|i|you)\b|(?-i:[A-Z])|@)", re.IGNORECASE
)
# Words that carry a quote: a possessive hands the quote on only before one of these
# ("REYES's message", "JONES' reply") or right before the quote, not in "from his brother's
# phone".
_QUOTE_NOUNS = (
    r"(?:texts?|messages?|repl(?:y|ies)|answers?|responses?|quotes?|words|statements?|remarks?|"
    r"posts?|emails?|notes?|comments?|tweets?|captions?|lines?|chats?|dms?|voicemails?)"
)
_POSSESSIVE_OF_QUOTE = (
    r"(?:\b(?!(?:it|that|he|she|what|there|here|where|how|this|let)['’]s\b)\w+['’]s\b|\w+s['’](?=\s))"
    rf"(?=(?:\s+[\w-]+){{0,2}}?\s+{_QUOTE_NOUNS}\b|[\s,:\"'“‘”’-]*$)"
)
# A stop after a title ("Dr. Reyes") is no sentence break. Only titles that stand before a
# name: "St.", "Jr.", "No." can end a sentence ("from Main St. REYES shot back"), so they
# break. A single letter is not excused: "Exhibit A. REYES shot back" is a break, so
# "J. Reyes" fails closed.
_NOT_A_TITLE = "".join(
    rf"(?<!\b{t})"
    for t in (
        "Dr",
        "Mr",
        "Mrs",
        "Ms",
        "Sgt",
        "Det",
        "Lt",
        "Ofc",
        "Cpl",
        "Capt",
        "Prof",
        "Gen",
        "Col",
        "Insp",
        "Agt",
    )
)
# Words that can start a new clause with its own subject: "and REYES shot back", "as REYES
# shot back", "while he typed".
_JOINS = _JOINS_WORDS
# Between the writer's verb and the quote, anything that can hand the quote to someone else
# names no writer: a sentence break ('PETROV messaged REYES. REYES: "ok"'; a stop before a
# capital, so "2:31 p.m.:" and "Dr. Reyes" are no break), a relative or a joined clause
# ('PETROV texted REYES, who responded "ok"', '..., where REYES shot back', '..., and REYES
# shot back ...', '..., and @northstar shot back'), a possessive of the quoted words
# ('PETROV replied to REYES's message "ok"', "... JONES' reply ...", "..., and her reply
# was"), or
# words said to come from someone else ('PETROV wrote a report with the quotes from REYES,
# "ok"'). "and" joins a clause only before a pronoun or a name with words of its own:
# 'PETROV texted REYES and SMITH: "ok"' is one writer, two recipients (an all-caps claim is
# checked by _CAPS_CLAUSE_RE). Time words ("before midnight") hand nothing on, nor does a
# contraction ("that it's").
_HANDED_ON_RE = re.compile(
    rf"[;!?]|{_NOT_A_TITLE}\.(?=\s+[(\[\"'“‘]*[A-Z@])|{_POSSESSIVE_OF_QUOTE}"
    r"|\b(?:who|whom|whose|which|where)\b"
    rf"|\b{_QUOTE_NOUNS}\s+(?:from|of|by)\b"
    rf"|\b(?:his|her|their|its|my|our|your)\s+(?:[\w-]+\s+){{0,2}}?{_QUOTE_NOUNS}\b"
    rf"|\b{_JOINS}\s+(?:(?:he|she|they|it|we|i|you)\b"
    r"|(?-i:(?:(?:[A-Z][\w'.-]*|@[\w.-]+)\s+){1,3}[a-z]))",
    re.IGNORECASE,
)
# The same joined clause in an all-caps claim: "AND REYES SHOT BACK", not "AND SMITH:".
_CAPS_CLAUSE_RE = re.compile(rf"\b(?i:{_JOINS})\s+(?:(?:[A-Z][A-Z'.-]*|@[\w.-]+)\s+){{1,3}}[A-Z]")
# Besides the checks above, every word between the writer's verb and the quote must be one
# that cannot hand the quote on: a person the expert created, an "@" handle, a title, a
# number, a capitalised word in a claim that is not all caps (a name; in an all-caps claim
# only a person the expert created counts), or one of these words (recipients, times, "two
# texts", a same-subject participle).
# Any other word ("annoyed", "REPORT", "shot") names no writer: the guard above lists
# phrasings that hand a quote on, and this one keeps a phrasing it does not know from
# naming the wrong person.
# What a whole alias stands in as between a writer's verb and the quote (_plain_between).
_ALIAS_STAND_IN = "Aliasname"

_BETWEEN_WORDS = frozenset(
    {
        *_SAME_SUBJECT_FORMS,
        *_NOUN_FORMS,
        "to", "and", "that", "it", "back", "at", "on", "before", "after", "around",
        "message",  # "PETROV sent the Telegram message 'ok'"
        # "told REYES by iMessage", "wrote to the Discord user X", "told X in a Zoom chat"
        "by", "via", "in", "user", "account", "chat",
        "a", "an", "the", "these", "those", "some", "several", "two", "three", "four",
        "five", "six", "seven", "eight", "nine", "ten",
        "a.m", "p.m", "am", "pm", "midnight", "noon", "morning", "afternoon", "evening",
        "night", "today", "yesterday", "monday", "tuesday", "wednesday", "thursday",
        "friday", "saturday", "sunday", "january", "february", "march", "april", "may",
        "june", "july", "august", "september", "october", "november", "december",
    }
)  # fmt: skip
_TITLES = frozenset(
    t.casefold()
    for t in ("Dr", "Mr", "Mrs", "Ms", "Sgt", "Det", "Lt", "Ofc", "Cpl", "Capt", "Prof",
              "Gen", "Col", "Insp", "Agt", "Agent", "Officer", "Detective")
)  # fmt: skip
# A name right after one of these is not the one who wrote: 'a friend of PETROV texted ...',
# 'someone posing as PETROV texted ...'. A plain "As PETROV texted ..." still names him.
_POSSESSIVE_BEFORE = re.compile(r"['’]s\s*$", re.IGNORECASE)
_NOT_THE_WRITER_BEFORE = re.compile(
    r"(?:\b(?:of|for|to|with|by|from|via|behind|about|like|than|posing\s+as|"
    r"pretending\s+to\s+be|impersonating))\s*$",
    re.IGNORECASE,
)


# What leads a quote that is a message, right before its opening mark: a verb of saying or
# writing, alone or with the one it went to ('PETROV texted REYES "ok"', 'a message reading
# "ok"'), a word for a message ('the Telegram message "ok"'), or a colon. Not a name's lead-in
# ('the contact saved as "Marc"', 'the LINE user "DFIR Two"').
_SAYING = (
    r"wrote|writes|writing|texted|texts|texting|told|tells|sent|sends|sending|said|says|saying|"
    r"messaged|replied|replies|replying|asked|asks|posted|posts|stated|states|stating|answered|"
    r"responded|typed|read|reads|reading"
)
# the verb that makes a quote at a clause's start its subject ('"ThisIs DfirTwo" asked',
# '"Petrov" then wrote'):
# a verb of saying, never a trailing phrase ('"Petrov" on Telegram'; CodeRabbit on #265)
# no comma between: '"Petrov", wrote REYES' is the message REYES wrote (CodeRabbit on #265)
_SUBJECT_AFTER_QUOTE_RE = re.compile(rf"\s*(?:then\s+)?(?:{_SAYING})\b", re.IGNORECASE)
# Words that may name who sent a quoted message, anywhere outside quotes ("which @northstar
# sent", "after receiving it from X", "writing"): with any of them, no record_time is made
# without a sender, so a writer the claim names is never left untested (PAST-30 fill a). "a
# message reading" names no one.
_NAMES_A_WRITER_RE = re.compile(
    rf"\b(?:(?!read\b|reads\b|reading\b)(?:{_SAYING})|from|by|via)\b", re.IGNORECASE
)
# After the verb, the one it went to may be written with "to", "the" or as a number, and the
# app it went by after or before them ('wrote to SUBJECT-1 on WhatsApp "..."', 'texted
# (212) 555-0199 by iMessage "..."', 'told REYES via Signal direct message "..."'). These words
# only mark the quote as a message: no party or app is read from them here.
_CUE_TO = rf"(?:\s+to)?\s+(?:(?:the\s+)?(?-i:{_RECIPIENT})|\+?\(?\d[\d\s().-]{{5,}}\d)"
_CUE_BY = (
    r"\s+(?:on|over|via|by|in|through|using)\s+(?:an?\s+|the\s+)?"
    r"(?-i:(?:[A-Z]|i(?=[A-Z]))[\w'.-]*)(?:\s+(?-i:[A-Z][\w'.-]*))?"
    r"(?:\s+(?:chat|messages?|direct\s+messages?|dms?|texts?|group|thread))?"
)
# A word for a message dated right before its quote is a cue too: 'the Wickr message of May 7,
# 2023, "..."' (PAST-30 fill a).
_MESSAGE_CUE_RE = re.compile(
    rf"(?:\b(?:{_SAYING})(?:{_CUE_TO})?(?:{_CUE_BY})?(?:{_CUE_TO})?|\b{_QUOTE_NOUNS}"
    rf"(?:\s+of\s+(?:{_DATE_RE.pattern}))?|:)\s*,?\s*$",
    re.IGNORECASE,
)


# A message's own words: "a Signal message (to X) reading". ("that read" leaves "read" as the
# nearest verb, which names no writer.)
_READING_RE = re.compile(
    r"\b((?:message|text|imessage|dm)(?:\s+to\s+Party)?)\s+reading\b", re.IGNORECASE
)


# A call's party is named plainly: not someone's ("PETROV's lawyer", "PETROV's phone"), and
# not someone acted for or spoken of ("on behalf of PETROV", "about REYES", "posing as X").
_NOT_A_PARTY_AFTER = re.compile(r"\s*['’]s\b", re.IGNORECASE)
_NOT_A_PARTY_BEFORE = re.compile(
    r"\b(?:of|for|about|like|than|posing\s+as|pretending\s+to\s+be|impersonating)\s*$",
    re.IGNORECASE,
)
# A word that joins another clause ("after speaking with PETROV", "while REYES waited"): a
# name there may belong to another event, so code reads no call party from such a claim.
_CLAUSE_JOINER_RE = re.compile(
    r"\b(?:but|then|while|when|whereas|although|though|because|since|until|unless|after|"
    r"before|so|who|whom|whose|which|where)\b",
    re.IGNORECASE,
)
# What may be a call's party whatever the case knows: a handle, an address, or a run of five
# or more digits.
_UNREAD_PARTY_RE = re.compile(r"@[\w.-]*\w|\S+@\S*\w|(?<![\w-])\+?\d[\d\s().-]{3,}\d(?![\w-])")
# An address a no-contact claim may write as its other party: "kay@example.org".
_ADDRESS_PARTY_RE = re.compile(r"(?<![\w.+@-])[\w.+-]*\w@\w[\w-]*(?:\.[\w-]*\w)+(?![\w@])")
# Words that hand on what another wrote: 'REYES forwarded what PETROV posted: "ok"'.
_PASSED_ON_RE = re.compile(
    r"\b(?:forward\w*|quot(?:e|ed|es|ing)|relay\w*|repost\w*|shared|screenshot\w*)\b",
    re.IGNORECASE,
)
# 'SUBJECT-2 instructed SUBJECT-1 by Signal to destroy evidence, writing "..."': the one who
# instructed is the subject of "writing" (PAST-30 fill b). Between them only the recipient,
# the app, and a short errand in lower-case words (checked against _ERRAND_STOP).
_ERRAND_RE = re.compile(
    rf"(?<![\w@])(?P<name>[A-Z][\w'.-]*(?:\s+[A-Z][\w'.-]*){{0,2}})\s+"
    r"(?i:instructed|told|asked|directed|ordered|urged)\s+"
    rf"(?P<to>{_RECIPIENT})"
    r"(?:\s+(?i:by|via|on|over)\s+(?P<app>[\w]+(?:\s+[\w]+){0,2}?))?"
    r"\s+to\s+(?P<errand>[a-z]+(?:\s+[a-z]+){0,5})\s*,\s*writing\s*:?\s*[\"“‘']?\s*$"
)
# Errand words that may bring in someone else's words or another clause.
_ERRAND_STOP = frozenset(
    {
        "and", "but", "or", "then", "who", "whom", "whose", "which", "where", "when", "while",
        "he", "she", "they", "it", "we", "i", "you", "him", "her", "them", "his", "their",
        "its", "my", "our", "your", "message", "messages", "text", "texts", "reply", "words",
        "post", "email", "note", "chat", "what", "that",
    }
)  # fmt: skip
# The wordings fill b reads a sender from, for the cheap test before them.
_SENDER_WORDS_RE = re.compile(r"\bwriting\b|\breceiving\s+it\s+from\b", re.IGNORECASE)
# '... the Kik message "..." after receiving it from thisisdfirtwo_dm7@talk.kik.com.': the one
# it came from sent it (PAST-30 fill b). Only that wording, right after the quote, ending the
# claim.
_RECEIVED_FROM_RE = re.compile(
    r"^[\"”’']?\s*,?\s*(?:after|upon|on)\s+receiving\s+it\s+from\s+(?P<who>\S+?)\s*[.;]?\s*$",
    re.IGNORECASE,
)

# Words before the quote that say whose message it is ("PETROV's message", "a message from
# PETROV", "written by PETROV"): then receiving it from another names no sender (Codex on #169).
_ATTRIBUTED_BEFORE_RE = re.compile(
    r"['’]s\b|\b(?:from|by|written|sent|authored|composed)\b", re.IGNORECASE
)


def _last_end(pattern: re.Pattern[str], text: str) -> int:
    """Where the last match of the pattern in the text ends, or 0 when there is none."""
    return max((m.end() for m in pattern.finditer(text)), default=0)


def coverage_gap(
    claim: Claim,
    proposals: list[Proposal],
    names: frozenset[str] = frozenset(),
    events: tuple[case_events.CaseEvent, ...] = (),
) -> str | None:
    """What the kept proposals leave untested that the claim states, or None.

    A claim must not be judged on its easy parts: its key template must be there, a stated
    date must be tested by some time range, a stated time of day (outside quoted words) by a
    range that states one,
    and a quoted message, in a claim of any type, by a sender assumption: a meaning claim
    ("SUBJECT-2 told SUBJECT-1: \"...\"") is not tested with its writer unchecked. Outside a
    communication claim, a claim whose every quote is one of `names` (casefolded; a person's
    or an account's name: 'sent 13 messages to the Telegram user "Marcus R"') quotes no
    message. A day the claim ties to one of `events` (the case's readable events,
    `event_windows`) is a stated date too: "The day after the RAID, PETROV wrote ..." is not
    tested on its sender alone. So is a month or a year the claim writes outside quoted words
    ("In April 2023", "during 2023"), and a day it dates from another ("Two days before the
    LOCKER BURGLARY", "the next morning"), whether or not that other day is a defined event.
    """
    kept = {p.template_id for p in proposals}
    needed = REQUIRED_TEMPLATES.get(claim.claim_type, frozenset())
    if needed and not (kept & needed):
        return f"no usable {' or '.join(sorted(needed))} assumption"
    windows = [p.params.get("window") for p in proposals if isinstance(p.params, dict)]
    raws = [w.raw for w in windows if w is not None]
    if date_mentions(claim.text) and not raws:
        return "the claim states a date but no assumption tests a time range"
    bare = _unquoted(claim.text)
    if not raws and (_MONTH_YEAR_RE.search(bare) or _YEAR_RUN_RE.search(bare)):
        # "In April 2023, PETROV wrote ...": a month or a year dates the claim as a day does,
        # so it is never judged on its sender alone.
        return "the claim states a month or a year but no assumption tests a time range"
    if events and not raws and event_windows(claim.text, list(events)):
        return "the claim is dated by a defined event but no assumption tests a time range"
    if not raws and _RELATIVE_DAY_RE.search(bare):
        # "Two days before the LOCKER BURGLARY, SUBJECT-1 texted ...": a case with no
        # readable event for it still dates the claim (case05 C04, a false SUPPORTED).
        return "the claim dates itself from another day but no assumption tests a time range"
    if time_mentions(_unquoted(claim.text)) and not any(time_mentions(r) for r in raws):
        return "the claim states a time of day but no time range states one"
    timed = [
        p
        for p in proposals
        if _tested(p.template_id) and isinstance(p.params, dict) and p.params.get("window")
    ]
    if timed and _states_seconds(_unquoted(_flat(_nfc(claim.text)))):
        # "at 9:31:04": no check tests a time to the second, whatever path its range took
        # (CodeRabbit on #265); a range only an event or a meaning holds has no check, and the
        # expert who carries it reads the seconds (Claude review on #265)
        return "the claim states a time to the second, which no check tests"
    if _QUOTED_MESSAGE.search(claim.text) and "sender" not in kept:
        quotes = [m.group(0)[1:-1].strip() for m in _QUOTE_SPAN_RE.finditer(_flat(claim.text))]
        if claim.claim_type is ClaimType.COMMUNICATION or any(
            _nfc(q).casefold() not in names for q in quotes
        ):
            return "the claim quotes a message but no assumption tests who sent it"
    return None


NOT_READ = "not tested, because no check read these words of the claim: "
# A range whose words may or may not hold the record that decides the claim.
ON_THE_EDGE = (
    "not tested, because a record falls in the {} that opens or closes the claim's time range, and"
    " these words may or may not include it: "
)
MANY_RANGES = (
    "not tested, because these words can mean more than one time range, and the checks do not give"
    " the same answer for each: "
)
LONGER = (
    'not tested, because the claim gives a length of "{}", and a call up to a quarter longer may be'
    " what it means: {}"
)
NOT_ANSWERED = (
    "not tested, because the claim says the two spoke on a call, and code finds no answered {}call"
    " in that time that it can tie to both of them"
)
# Where a claim turns from the quoted words to what they meant.
_MEANS_RE = re.compile(
    r"\b(?:meant|means?|meaning|referred|referring|refers|(?:shows?|showed|showing|told\s[^.]{1,60})"
    r"\s+that)\b",
    re.IGNORECASE,
)


_FOR_A_DAY_RE = re.compile(rf"\bfor\s+((?:{_WD_RE}|{_MONTH_RE})\b)", re.IGNORECASE)
_QUOTE_JOIN_RE = re.compile(r"[\"\u201d]\s*,?\s*and\s+$", re.IGNORECASE)
_ON_A_CALL_RE = re.compile(r"\b(?:on|during|in)\s+an?\s+(?:[\w-]+\s+){0,2}calls?\b", re.IGNORECASE)


# "using Item 1", "from PETROV's phone": where a message was sent from, or found
_USED_LEAD_RE = re.compile(
    r"\b(?P<w>using|used|from|on|in|via|through|by|with)\s+(?:the\s+)?$", re.IGNORECASE
)
_THEIR_PHONE_RE = re.compile(
    r"['’]s\s+(?:[\w-]+\s+){0,2}?(?:phone|telephone|device|handset|account|WhatsApp|Telegram|"
    r"Signal|Instagram|Snapchat|Facebook|Messenger|Viber|WeChat|Kik|LINE|Discord)\b",
    re.IGNORECASE,
)


def _years_on(t: datetime, n: int) -> datetime:
    """The same day and clock time `n` years on; February 29 becomes March 1."""
    try:
        return t.replace(year=t.year + n)
    except ValueError:
        return t.replace(year=t.year + n, month=3, day=1)


def _listed(words: Iterable[str]) -> str:
    return ", ".join(f'"{w}"' for w in words)


# How `range_words` reads the dates, times and zones of a claim: as this module reads them.
_DATE_TIMES = range_words.Reader(
    dates=lambda text: [
        (m.span(), [(d.month, d.day, d.year) for d in date_mentions(m.group(0))])
        for rx in (_DATE_RE, _NUM_DATE_RE)
        for m in rx.finditer(text)
    ],
    times=lambda text: [(m.span(), time_mentions(m.group(0))) for m in _ANY_TIME_RE.finditer(text)],
    zones=WRITTEN_ZONES,
)

# ---------------------------------------------------------------- words no check reads

# The words a claim whose checks alone can make it SUPPORTED (communication, timing and count,
# rules 0.5.0 "checked") may hold outside quoted words, names, numbers, handles, apps and its
# stated dates and times: the parts its checks read (who wrote or called whom, on which app,
# when, how long, how many), and words that state nothing. Any other word may state something
# no check reads ("SUBJECT-2 read the message at 9:21 a.m.", "sent a photo", "the first
# message that day", "while driving", "SUBJECT-2 never replied"), so code adds a core event
# assumption beside the checks and only an expert can carry the claim (`unread_words`; the v5
# failure hunt, 2026-11-16: each of those was a SUPPORTED on its checks alone).
_PLAIN_WORDS = frozenset(
    # words that state nothing
    "a an the of to on at in by and or with from for via over using through into onto as "
    "is was were are be been being has had have did do does that which who whom whose this "
    "these those it its it's their his her hers them they he she him its own each other one "
    "another either s also then"
    # writing, sending and calling
    " wrote write writes writing written sent send sends sending texted text texting "
    "messaged message messaging told tell tells telling asked ask asks asking said "
    "say says saying "
    "stating stated placed place places placing made "
    "make chat "
    "communicated communication communications contact contacted contacting dm "
    "outgoing incoming user users account accounts id identifier handle username "
    "name named names party number numbers telephone phone phones cellular "
    "cell mobile line app application platform service thread messenger"
    # the phone's own records
    " record records recorded log logs logged hold holds held contain contains contained entry "
    "entries"
    # times and lengths
    " about approximately approx around roughly nearly almost circa between until till "
    "during before after since prior am pm a.m p.m noon midnight morning afternoon evening "
    "night time local eastern central mountain pacific standard daylight zone utc gmt edt est "
    "cdt cst mdt mst pdt pst et ct mt pt day days date dates hour hours hr hrs minute minutes "
    "min mins second seconds sec secs half quarter early late "
    "monday tuesday wednesday thursday friday saturday sunday january february march april "
    "may june july august september october november december jan feb mar apr jun jul aug "
    "sep sept oct nov dec"
    " at over under one".split()
)
# Words plain only when a kept core row reads them (Claude review on #265: "after a Telegram
# call", "one of two messages that day" or "over two hours" passed on a message's sender and
# time checks alone): a call's words when a row tests a call, a count's when a row counts, a
# length's when a row tests a call's length. Each set is keyed by what `unread_words` is told
# the rows test.
_GATED_WORDS = {
    "call": frozenset(
        "called call calling phoned phoning dialed dialled rang spoke speak speaks spoken "
        "talked talk talks".split()
    ),
    # "sent @northstar messages", "some texts", "calls": more than one record, which a sender,
    # time or call row (each one record) never reads; plain only beside a count (Claude review
    # on #265)
    "count": frozenset(
        "least most more fewer less than exactly total dozen dozens hundred zero two three four "
        "five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
        "eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety times "
        "messages texts imessages chats dms calls some".split()
    ),
    # "PETROV and @northstar both wrote": a message from each, read only by a count that sets
    # each way (Claude review on #265)
    "both_ways": frozenset({"both"}),
    # "PETROV received a call from REYES", "REYES was called by PETROV": who was on the other
    # end, read only by a row that reads a call's direction (`caller`); a sender row binds the
    # sender alone, so "PETROV received from @northstar" on a sender row for PETROV passed on
    # PETROV's own message (Claude review on #265)
    "direction": frozenset("received receive receives receiving".split()),
    # "a call that was answered and lasted ...": a call with a tested length was answered.
    # "connected" says the same: a tested length is never below one second (duration_range),
    # so a call the row finds with it connected (coverage recount 2026-11-21).
    "length": frozenset("lasted lasting lasts length duration long answered connected".split()),
    # "saved as": a contact entry's words, read by its row; a side named as a saved contact
    # or a number ('the number saved as "X"') still keeps its event (`unread_words`, filler 15)
    "contact": frozenset("saved stored listed".split()),
    # "exchanged messages", "had a conversation": messages between both sides, which only a
    # count of both sides reads, never one sender row (Claude review on #265)
    "each_way": frozenset(
        "exchanged exchange exchanges exchanging conversation conversations chatted".split()
    ),
}
_SPOKEN_NUMBERS = "|".join(
    sorted(
        _GATED_WORDS["count"]
        - set(
            "least most more fewer less than exactly total times messages texts imessages chats "
            "dms calls some".split()
        ),
        key=len,
        reverse=True,
    )
)
# "about two minutes", "one and a half hours": a length, plain when a row tests the call's
# length
_SPOKEN_LENGTH_RE = re.compile(
    rf"\b(?:(?:{_SPOKEN_NUMBERS}|one|and|a|an|half)[\s-]+)+(?:seconds?|minutes?|hours?|"
    r"secs?|mins?|hrs?)\b",
    re.IGNORECASE,
)
# What follows an ordinal "second" before a call: "a second call", "a second outgoing
# WhatsApp telephone call", "a second-WhatsApp call". Any run of the call's own words up to
# "call", split by spaces or hyphens as `_words` splits them, never a word count: an app's
# name may be several words (CodeRabbit on #279). The run stops at a word that starts another
# phrase. A word and its separators never share a character, so a run of hyphens is read in
# one way only (Claude review on #279: "--" after "second" took seconds).
_CALL_NOUN_RUN = (
    r"[\s-]+(?:(?!(?:and|or|but|then|that|which|who|to|from|with|the|a|an|before|after|when|"
    r"while)\b)\w+[\s-]+)*?calls?\b"
)
# A length that ends in "second" may be an ordinal: "a second", "and a second", "the
# thirty-second". It is read as a tested length only where it is part of the length a row
# tests: "lasted a second" when the row tests one second, "one minute and a second" (or "one
# minute, and a second") when it tests 61 seconds, and its clause ends right after it. Anywhere
# else it is an ordinal and stays a word no check reads: "placed a second, telephone call", "for
# a second time", "over a second line", "two minutes, and a second call", "about two minutes,
# and a second to (212) 555-0199" (a second call; Claude review on #279).
_SECOND_ORDINAL_FORM_RE = re.compile(
    r"(?:and\s+)?(?:a|an|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[\s-]+second",
    re.IGNORECASE,
)
_SECOND_LENGTH_LEAD_RE = re.compile(
    r"\b(?:lasted|lasting|lasts|last|for|of|about|approximately|roughly|nearly|almost|around|"
    r"just|only|over|under|exactly|some)\s+$",
    re.IGNORECASE,
)
# A claim that its one call was answered (policy P1, Arsh, 2026-12-09: "answered means at
# least 1 second"): the call's time row tests a length of one second to a day. Only the plain
# forms: "answered a call", "picked up the incoming call", "a call that was answered". A claim
# with a negation, a missed or declined call, more than one call word or a length of its own
# is never read so.
ANSWERED_S = (1, 86400)
_ANSWERED_CALL_RE = re.compile(
    r"\b(?:answered|picked\s+up)\s+(?:an?\s+|the\s+|(?:his|her|their)\s+)?(?:incoming\s+)?"
    r"(?:(?:phone|telephone|cell(?:ular)?)\s+)?call\b(?!s)"
    r"|\bcall\s+(?:that\s+|which\s+)?(?:was|got)\s+answered\b",
    re.IGNORECASE,
)
_NOT_ANSWERED_RE = re.compile(
    r"\b(?:not|never|no|without|unanswered|missed|declined|rejected|voicemails?|video|"
    r"facetime)\b|n't\b",
    re.IGNORECASE,
)


def answered_call(claim_text: str) -> bool:
    """True when the claim says its one call was answered, in a plain form, with no length,
    negation or second call (`_ANSWERED_CALL_RE`)."""
    text = _unquoted(_nfc(claim_text))
    return (
        text == _nfc(claim_text)
        and len(_ANSWERED_CALL_RE.findall(text)) == 1
        and len(_CALL_WORD_RE.findall(text)) == 1
        and not _NOT_ANSWERED_RE.search(text)
        and not _SPOKEN_LENGTH_RE.search(text)
        and not _DIGIT_LENGTH_RE.search(text)
        and not _UNTESTED_LENGTH_RE.search(text)
    )


# A length written in digits: "90 seconds", "1 minute", "a 30-second call" (CodeRabbit and
# Claude review on #279)
_DIGIT_LENGTH_RE = re.compile(
    r"(?<![\w.,:/])\d+(?:\.\d+)?(?:(?:\s*-\s*|\s*)(?:seconds?|secs?|minutes?|mins?|hours?|hrs?)"
    r"|[smh])\b",  # "a 30s call" (Claude review on #279)
    re.IGNORECASE,
)
# What may part two pieces of one length: "two minutes and 30 seconds", "one minute, and a
# second" (whose "and" the second piece holds)
# ("1 min. 40 sec.": a full stop only after an abbreviated unit, never a sentence break)
_LENGTH_JOIN_RE = re.compile(
    r"(?:(?:(?<=min)|(?<=mins)|(?<=sec)|(?<=secs)|(?<=hr)|(?<=hrs))\.)?\s*,?\s*(?:and\s+)?",
    re.IGNORECASE,
)
_HALF_AFTER_RE = re.compile(r"\s+and\s+a\s+half\b", re.IGNORECASE)
_ARTICLE_BEFORE_RE = re.compile(r"an?[\s-]+(?=\w+[\s-]+\w)", re.IGNORECASE)
_SECOND_CLAUSE_END_RE = re.compile(r"\s*(?:$|[.!?](?:\s|$))")
_SECOND_LENGTH_END_RE = re.compile(
    r"\s*(?:$|[.,;:!?)\]\u2014\u2013])|\s+(?:and|or|but|then|on|in|according|per)\b",
    re.IGNORECASE,
)


def _may_be_a_length(text: str, m: re.Match[str]) -> bool:
    """Whether a stated length `m` may be read as a length at all. One whose words could be an
    ordinal ("a second", "and a second") may be only where its clause ends right after it, and
    a lone "a second" only where a length word leads into it ("lasted a second")."""
    words = m.group(0).casefold()
    if not _SECOND_ORDINAL_FORM_RE.fullmatch(words):
        return True
    if words.startswith("and"):
        # ", and a second on Item 1" (or ", and a second, on Item 1") may be a second call by
        # ellipsis: only a sentence's end closes this form, and never after a comma ("one
        # minute, and a second." may be a second call too; Claude review on #279)
        if text[: m.start()].rstrip().endswith(","):
            return False
        return bool(_SECOND_CLAUSE_END_RE.match(text, m.end()))
    if not _SECOND_LENGTH_END_RE.match(text, m.end()):
        return False
    return bool(_SECOND_LENGTH_LEAD_RE.search(text, 0, m.start()))


def _tested_lengths_in(
    text: str, lengths: Collection[tuple[int, int]]
) -> tuple[list[tuple[int, int]], list[str]]:
    """The spans of the lengths `text` states that a row tests (`lengths`, each as
    `duration_range` reads it), and the words of every other length it states. A length may
    be written in parts ("two minutes and 30 seconds", "one minute, and a second", "a minute
    and a half"): each run of parts is read whole and in every shorter run, and a part is
    tested only where a run holding it gives a tested length. "a 30 second call that lasted
    about two minutes" beside a row testing about two minutes leaves "30 second" a length no
    row tests (Claude review on #279)."""
    tested = {tuple(x) for x in lengths}
    found = sorted(
        [*_SPOKEN_LENGTH_RE.finditer(text), *_DIGIT_LENGTH_RE.finditer(text)],
        key=lambda m: m.start(),
    )
    runs: list[list[re.Match[str]]] = []
    for m in found:
        if not _may_be_a_length(text, m):
            runs.append([])  # an ordinal parts the runs around it
        elif runs and runs[-1] and _LENGTH_JOIN_RE.fullmatch(text, runs[-1][-1].end(), m.start()):
            runs[-1].append(m)
        else:
            runs.append([m])
    spans: list[tuple[int, int]] = []
    covered: set[int] = set()
    # a tested length covers one stated length only: "lasted 100 seconds and a call of 100
    # seconds" states a second call no row tests (Claude review on #279)
    used: set[tuple[int, int]] = set()
    for run in runs:
        hits: set[tuple[int, int]] = set()
        for i, first in enumerate(run):
            for j in range(i, len(run)):
                ends = [run[j].end()]
                if (half := _HALF_AFTER_RE.match(text, run[j].end())) is not None:
                    ends.append(half.end())
                # "a ninety second call": the article before a length is no part of it
                starts = [first.start()]
                if (art := _ARTICLE_BEFORE_RE.match(text, first.start())) is not None:
                    starts.append(art.end())
                for start, end in ((a, b) for a in starts for b in ends):
                    try:
                        got = duration_range(text[start:end], text, the_calls=False)
                    except Reject:
                        continue
                    if got not in tested or got in used:
                        continue
                    hits.add(got)
                    spans.append((start, end))
                    covered.update(m.start() for m in run[i : j + 1])
        used |= hits
    untested = [" ".join(m.group(0).casefold().split()) for m in found if m.start() not in covered]
    return spans, untested


# A side named as a saved contact or a phone number by what the log shows (`unread_words`)
_CONTACT_SHOWN_RE = re.compile(r"\b(?:contact|number)\s+(?:displayed|shown)\s+as\b", re.I)
# A side written as a saved contact or a phone number by name, which no check reads: 'the
# contact "Marc Garage"', "the contact named Marc", "his contact saved as Marc", 'the phone
# number "Marc Garage"', "the number Marc Garage", "contact Marc Garage" (Claude review on
# #279; filler 15). Up to three words may stand before the noun ("his saved contact", "the
# WhatsApp number"). A bare "contact" ("made contact with") stays plain, and so does a phone
# written as a number ("the number (212) 555-0199"), the side a check reads. The quote is
# looked for in the text before quotes are blanked.
_SIDE_ART = r"(?:the|a|an|his|her|their|its|my|your|our)"
# A call's or a message's verb, in every form, for the matchers below (Claude review on #282)
_CALL_VERBS = (
    r"call(?:s|ed|ing)?|phon(?:e|es|ed|ing)|r(?:ang|ung|ings?|inging)|dial(?:s|l?ed|l?ing)?"
    r"|text(?:s|ed|ing)|messag(?:ed|ing)"
)
# Where a saved contact's owner may stand: an article, a possessive, or a capitalised name's
# possessive ('"Marc Garage", REYES's contact', Claude review on #282)
_SIDE_OWNER = rf"(?:{_SIDE_ART}|(?-i:[A-Z][\w.-]*)['’]s|(?-i:[A-Z][\w.-]*[sS])['’](?!\w))"
# A capitalised word before the noun is a name ("WhatsApp"), never a call's word: in "PETROV
# CALLED CONTACT MARC GARAGE" the call's word must stay before the match (CodeRabbit on #282)
_SIDE_CALL_WORD = rf"(?:{_CALL_VERBS}|texts?|messages?|wrote|sent|from|with|to)\b"
# Words before "number" or "contact" that describe it and name no side, in capitals too
_PLAIN_BEFORE_NOUN = frozenset(
    {
        "saved", "own", "phone", "cell", "cellphone", "mobile", "telephone", "unknown", "same",
        "other", "another", "new", "old", "first", "second", "third", "last", "different",
        "private", "blocked", "hidden", "withheld", "restricted", "foreign", "international",
        "local", "business", "personal", "work", "home", "landline", "burner", "prepaid", "main",
        "primary", "only", "single", "unsaved", "unidentified", "unlisted", "listed",
    }
)  # fmt: skip
# "a local number", "his own contact": a plain word before the noun (Claude review on #282)
_SIDE_WORDS = (
    rf"(?:(?:(?:{'|'.join(sorted(_PLAIN_BEFORE_NOUN, key=len, reverse=True))})\b"
    rf"|(?!{_SIDE_CALL_WORD}|{_SIDE_ART}\b)(?-i:[A-Z][\w-]*))\s+){{0,3}}"
)
_SIDE_NAMED_RE = re.compile(
    rf"\b(?:(?P<art>{_SIDE_OWNER})\s+)?{_SIDE_WORDS}(?P<noun>contacts?|numbers?)\b"
    r"(?:\s+(?:entry|card|name)\b)?"
    r"(?:\s+(?P<how>named|called|(?:saved|listed|stored)\s+(?:as|for|under)|belonging\s+to"
    r"|(?:with|by|under)\s+the\s+name)\b)?"
    r"(?:\s+(?:for|under)\b)?",  # 'the contact for "Marc Garage"' (Claude review on #279)
    re.I,
)
_OPEN_QUOTE_RE = re.compile(r"[\s,:\u2013\u2014-]*[\"“‘']")  # 'his contact, "Marc"'
# What names a saved contact right after "the contact": a name, a number or a handle ("the
# contact Marc Garage", "his contact (212) 555-0199"), never "a contact that lasted" or "the
# contact between PETROV and REYES" (Claude review on #279)
_NAME_AFTER_RE = re.compile(  # "THE CONTACT BETWEEN PETROV AND REYES" too (Claude review on #282)
    r"[\s,:\u2013\u2014-]+(?!(?:between|that|which|with|for|lasting|lasted)\b)"
    # in capitals "WITH", "FOR", "THAT" and "WHICH" still name a side, as in filler 14 ("THE
    # CONTACT THAT PETROV CALLED WAS MARC GARAGE"); a name may start with
    # "Number" ("the contact Number One", CodeRabbit on #282)
    r"(?!(?:BETWEEN|LASTING|LASTED)\b)"
    r"(?:[A-Z0-9(+@]|[\"“‘']|[\w.%+-]+@)"
)
# What names a side right after "the number": a name or a handle, never the phone itself
# ("the number (212) 555-0199") or "a number of calls" (filler 15)
# never "THE NUMBER OF CALLS", "THE NUMBER ON WHATSAPP" or "THE NUMBER TWICE" (Claude review)
_NUMBER_NAME_AFTER_RE = re.compile(
    r"[\s,:\u2013\u2014-]+(?!(?:of|on|at|in|from|to|with|for|and|or|via|over|by|between|that"
    r"|which|is|was|he|she|they|it|twice|once|again|back|later|earlier|then|also|two|three"
    r"|four|five|six|seven|eight|nine|ten)\b)(?:(?-i:[A-Z])|@|[\w.%+-]+@)",
    re.I,
)
# The capitalised word that goes on with a name ("REYES Garage"), and the words that never do
# ("REYES ON WHATSAPP", "REYES TWICE"): a name the checks read is plain only when it ends
# where the read name ends (CodeRabbit on #282)
_NAME_GOES_ON_RE = re.compile(r"[ \t]+((?-i:[A-Z])[\w.\-]*)")
_NAME_STOP_WORDS = frozenset(
    "of on at in from to with for and or via over by between that which is was he she they it"
    " twice once again back later earlier then also two three four five six seven eight nine"
    " ten".split()
)
# A bare "contact" or "number" before a capitalised name, right after a call's or a message's
# word: "called contact Marc Garage", "a call to number Marc Garage", "texted contact Marc
# Garage", never the verb ("told him to contact Marc Garage", "Contact PETROV later") (filler
# 15; Claude review on #282)
_CAP_AFTER_RE = re.compile(r"\s+(?-i:[A-Z])", re.I)
_CALL_BEFORE_CONTACT_RE = re.compile(  # "was calling the number called X" (Claude review)
    rf"(?:\b(?:{_CALL_VERBS}|from|with|(?:wrote|sent)\s+to)"
    r"|\b(?:calls?|messages?|texts?)\s+(?:to|from|with))\s+$",
    re.I,
)
# A saved contact or a number written after the name: '"Marc Garage" (a contact of REYES)',
# '"Marc Garage", his contact,', '"Marc Garage" on WhatsApp, his contact', '"Marc Garage" —
# his contact —', '"Marc Garage", who is his contact', '"Marc Garage", a number' (Claude
# review on #279; filler 15). Each names its separator `sep`, which must stand outside every
# quote. Right after a quoted name ('"Marc Garage", a contact of his', '"Marc Garage" (a
# contact with whom he spoke)') any words may follow, as in filler 14. In brackets anywhere
# else, or later in a sentence with a party's quoted name, a "contact" is never "a contact that
# lasted", "a contact for two minutes" or "the contact between", and a "number" must end its
# phrase: "(a number the log shows)" is a count's (Claude review on #282). Nothing is read
# after a word with no quoted name before it ("12 messages, a number the log confirms",
# "REYES, which was the number of calls"), and never the phone itself (", the number (212)
# ...").
# A quote right after a call's or a message's word is the side ('phoned "Marc Garage"'), for the
# words after it (Claude review on #282); a quoted message read as one only holds an event.
# What makes "the number called X" name the number rather than the call's verb: a call's word,
# or a word that reaches a side ("spoke to the number called Marc Garage") (Claude review)
_NUMBER_CALLED_NAMED_RE = re.compile(
    rf"(?:\b(?:{_CALL_VERBS}|from|with|to|and|between|of|reached|contacted"
    r"|(?:wrote|sent|spoke|talked)\s+to)"
    r"|\b(?:calls?|messages?|texts?)\s+(?:to|from|with))\s+$",
    re.I,
)
_PRONOUN_RE = re.compile(r"(?:him|her|them|me|us|you|it)\b", re.I)
_CALL_BEFORE_QUOTE_RE = re.compile(
    rf"\b(?:{_CALL_VERBS})\s*$",
    re.I,
)
_SIDE_SEP = r"\s*(?:[,;:\u2013\u2014]|\s-{1,2}|--)\s*"  # '"X": his contact' (Claude review)
_SIDE_NOUN = (  # never "a number of times" (Claude review on #282)
    rf"{_SIDE_WORDS}(?P<noun>contacts?|numbers?)\b(?!\s*[\d(+])"
    r"(?!(?:(?<=number)|(?<=numbers))\s+of\b(?!\s+(?:his|her|hers|their|theirs|mine|yours|ours)\b))"
)
# A length or a count after "a contact of": "of two minutes", "of about 3 minutes", "of a
# minute", never an owner ("a contact of the phone", "a contact of his") (Claude review on #282)
_A_LENGTH = (
    r"(?:(?:about|around|roughly|nearly|almost|over|under|just|some|only|less\s+than"
    r"|more\s+than|at\s+least)\s+)?"
    r"(?:\d|(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty"
    r"|thirty|forty|fifty|sixty|ninety|several|few|many|half|a\s+few|a\s+couple|a\s+half"
    r"|an?\s+(?:second|minute|hour|moment|while)|(?:second|minute|hour|moment)s?)\b)"
)
_SIDE_NOT_A_SIDE = (  # "a contact of his" is an owner, never a length (CodeRabbit on #282)
    r"(?!\s+(?:that|which|lasting|lasted|between|with|for"
    rf"|of\s+{_A_LENGTH}))"
)
_SIDE_GUARD = (
    r"(?:(?:(?<=number)|(?<=numbers))(?=\s*(?:[,;.)\u2013\u2014]|-|$))"
    rf"|(?:(?<=contact)|(?<=contacts)){_SIDE_NOT_A_SIDE})"
)
# An owner before the noun, or a bare name: '"Marc Garage", REYES contact' (Claude review)
_SIDE_BY = rf"(?:{_SIDE_OWNER}\s+|(?=(?!(?i:contacts?|numbers?)\b)(?-i:[A-Z])[\w-]*\s))"
_SIDE_REL = r"(?P<sep>\b(?:who|which|that)(?:\s+(?:is|was|are|were)|['’]s))"
_SIDE_AFTER_RES = (
    re.compile(rf"[\"”’']\s*(?P<sep>\()\s*(?:{_SIDE_OWNER}\s+)?{_SIDE_NOUN}", re.I),
    re.compile(rf"(?P<sep>\()\s*(?:{_SIDE_OWNER}\s+)?{_SIDE_NOUN}{_SIDE_GUARD}", re.I),
    re.compile(rf"[\"”’'](?P<sep>{_SIDE_SEP}){_SIDE_BY}{_SIDE_NOUN}", re.I),
    re.compile(rf"[\"”’']\s*,?\s*{_SIDE_REL}\s+{_SIDE_OWNER}\s+{_SIDE_NOUN}", re.I),
    # '"Marc Garage" (who is a contact)' (Claude review on #282)
    re.compile(
        r"(?P<sep>\()\s*(?:who|which|that)(?:\s+(?:is|was|are|were)|['’]s)\s+"
        rf"(?:{_SIDE_OWNER}\s+)?{_SIDE_NOUN}{_SIDE_GUARD}",
        re.I,
    ),
)
# '"Marc Garage" on WhatsApp at 9:14 p.m., his contact': a party's quoted name earlier in the
# same stretch of words, before any other quote, never a quoted message ('wrote "ok" to
# REYES, his contact') (Claude review on #282). After an unquoted name ("REYES, a contact on
# WhatsApp") "contact" is the communication: the checks read REYES (Claude review on #282).
# The words after a quoted span (`_QUOTE_SPAN_RE`: double or single quotes, CodeRabbit on #282),
# within its sentence (Claude review on #282). The dot of a title or a company's short form
# ("Mr. Reyes", "Prof. Reyes", "Det. Reyes", "Acme Inc.", "Acme Co."), and of an initial in
# capitals ("J. Reyes", "U.S. Virgin Islands"), never ends the sentence; a letter-dot
# abbreviation's dot ("p.m.") ends it only before a word written like a sentence's first word
# ("p.m. On WhatsApp", not "p.m. EDT" or "p.m. Eastern"); "!" and "?" always end it (CodeRabbit,
# Claude review on #282). Months and street words ("Sept.", "Ave.") never end it either.
# Python's look-behinds are fixed width, so the short forms are grouped by length.
_SENTENCE_END = (
    r"(?:[!?]\s+(?-i:[A-Z])"
    r"|(?<!\b(?-i:[A-Z]))(?<!\b(?:mr|ms|dr|st|sr|jr|lt|mt|ft|co|lp))"
    r"(?<!\b(?:mrs|gen|col|sgt|det|rev|hon|gov|sen|rep|ofc|cpl|maj|pvt|inc|ltd|llc|plc|llp"
    r"|ave|apt|jan|feb|mar|apr|jun|jul|aug|sep|oct|nov|dec|hrs|est))"
    r"(?<!\b(?:prof|capt|insp|atty|supt|corp|bros|blvd|sept))(?<!\bapprox)"
    r"(?:(?<!\.[a-z])\.\s+(?-i:[A-Z])|(?<=\.[a-z])\.\s+"
    r"(?!(?:eastern|pacific|central|mountain|atlantic|alaska|hawaii|greenwich|local|daylight"
    r"|standard|time|zone|universal|coordinated|monday|tuesday|wednesday|thursday|friday"
    r"|saturday|sunday|mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun|january|february|march"
    r"|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun"
    r"|jul|aug|sep|sept|oct|nov|dec)\b)"
    r"(?-i:[A-Z][a-z])))"
)
# An apostrophe inside a word ("REYES's", "o'clock") is no quote, as in `_QUOTE_SPAN_RE`; the
# side may follow a comma, a semicolon or a dash, and a relative word ("which was his
# contact"), within 200 characters (Claude review on #282).
_SIDE_LATER_RE = re.compile(
    rf"(?:(?!{_SENTENCE_END})(?:[^\"“”‘’']|(?<=\w)['’](?=\w)|(?<=[sS])['’](?=\s))){{0,200}}?"
    r"(?P<sep>\s*(?:[,;:\u2013\u2014]|\s-{1,2}|--)\s*"
    r"(?:(?:who|which|that)(?:\s+(?:is|was|are|were)|['’]s)\s+)?)"
    rf"{_SIDE_BY}{_SIDE_NOUN}{_SIDE_GUARD}",
    re.I,
)
# A phone's own messages app written by the word that names it (never "texted" or "a text"):
# "on Telegram and SMS" names two apps (CodeRabbit on #265).
_PHONE_APP_WORD_RE = re.compile(r"(?i)\b(?:sms|mms|rcs|i-?messages?)\b")
# The kinds of a phone's own messages ("iMessage", "SMS") an import may store per message
# (contracts and schema 0.10.0, message_services). On an app that holds several (WIDER_APPS), a
# row for a claim that names only these reads the service itself, as a channel the checks
# admit (core/audit/checks/_common.py, SERVICE_CHANNELS), when the case stores it there.
_SERVICE_KINDS = frozenset({"imessage", "sms"})
# The words of an absence on those services that are plain ("did not exchange any iMessages
# with X"): the service's words, and "exchange", either way, as the absence check reads it.
_SERVICE_ABSENCE_WORDS = frozenset(
    "imessage imessages sms exchange exchanged exchanging exchanges".split()
)


def _named_in(noun: str, words: list[str]) -> bool:
    """True when a bare "contact" or "number" the forms after a name found is already a word
    of a phrase in `words` ("his phone number", "his contact number"), so the drop reason
    names it once (Claude review on #282)."""
    return noun in _SIDE_NOUNS and any(noun in w.split() for w in words if w != noun)


_SIDE_NOUNS = frozenset({"contact", "contacts", "number", "numbers"})


def _phone_kind(word: str) -> str:
    """The kind of a phone's own messages a word or an app's name writes ("SMS", "MMS",
    "RCS", "iMessage"), each kind apart: "i-Messages" is "imessage", "MMS" is no "sms"."""
    return re.sub(r"[-\s]", "", word.casefold()).replace("imessages", "imessage")


# Where a reply's sentence ends, for the quotes read after a reply word: never the dot of an
# abbreviation such as "p.m." ("replied to "X" at 9:14 p.m. EDT, "Lol."")
_SENTENCE_END_RE = re.compile(r"(?<!\.[A-Za-z])[.!?](?=\s+[A-Z]|\s*$)")
# A call "back": the other side called first, which no check reads (Claude review on #279)
_CALL_BEFORE_BACK_RE = re.compile(
    r"\b(?:call(?:ed|s|ing)?|rang|phoned|dial(?:l)?ed|ring(?:s|ing)?)\s+$", re.IGNORECASE
)

# A length no row tests, read as words no check reads: the spoken lengths, and "a quarter
# hour" (CodeRabbit on #265). Only `_SPOKEN_LENGTH_RE` is ever blanked as a tested length.
_UNTESTED_LENGTH_RE = re.compile(
    rf"\b(?:(?:{_SPOKEN_NUMBERS}|one|and|a|an|half|quarter|three-quarters?)[\s-]+(?:of\s+an?\s+)?)+"
    r"(?:seconds?|minutes?|hours?|secs?|mins?|hrs?)\b",
    re.IGNORECASE,
)
# A length's unit with no number before it ("spoke for hours", "for minutes and minutes", "an
# hours-long call"), or "for days": a length no row tests, read as words no check reads. A bare
# "second" ("DIAZ had it second") is an order no check reads too (validation overseer real-path
# probe on 47377c6, #312; Supported on main as well).
_BARE_UNIT_RE = re.compile(
    r"\b(?:seconds?|minutes?|hours?|secs?|mins?|hrs?)\b|"
    r"\b(?:for|over|lasted|lasting|lasts|took|spent)\s+"
    r"(?:(?:many|several|some|a\s+few|few|long|endless|countless)\s+)?(?:days|weeks)\b",
    re.IGNORECASE,
)
# A span word the window's own kept text does not hold ("until morning", "through the night",
# "since noon"): how long the act went on, which no row reads, whatever follows it (validation
# overseer real-path probe on 4ca3555, #312). Inside the kept window ("March 9 through March 12")
# the word is blanked with the window before this is read.
_SPAN_WORD_RE = re.compile(
    r"(?<![\w'\u2019])(?:until|untill|till|til|['\u2019]til|through|thru|throughout|since)\b",
    re.IGNORECASE,
)
# A weekday, a time zone or an app word the claim writes outside the kept window that no row
# reads (validation overseer real-path probe on 162406d, #312: "..., a Friday", "... Pacific
# time" and "a messaging app call" passed on a time row alone, on main too):
# - a weekday is freed only where `weekday_mismatch` (`_weekday_judgements`) reports judging it
#   against its date and finding it right, on the claim text `check_window` reads;
# - a zone is freed only where `written_zone` reports applying it to a core window
#   (`_zones_read`); "March 9, 2026 Pacific time" is read by none, so the range stays in the
#   phone's zone and the zone is a word no check reads;
# - beside a call row, an app word ("app", "messaging", "service") is read only by a row on an
#   app (`tests` "app"): the call log is no app.
_WEEKDAY_WORD_RE = re.compile(rf"\b(?:{_WD_RE})s?\b", re.IGNORECASE)
_ZONE_WORD_RE = re.compile(rf"(?<![\w'\u2019-])(?:(?i:{_ZONE})|{_CITY}|{_OTHER_ZONE}|{_ZONE_NAME})")
# a zone's word written alone ("..., Pacific.", "in the Pacific zone", "Mountain", "local"):
# held whatever follows it, as a zone name is (validation overseer probe on #332 ff6ed80)
_ZONE_LONE_WORD_RE = re.compile(
    r"(?<![\w'\u2019-])(?:pacific|mountain|central|eastern|atlantic|alaska|alaskan|hawaii|"
    r"hawaiian|standard|daylight|zones?|local|et|ct|mt|pt|est|edt|cst|cdt|mst|mdt|pst|pdt|"
    r"utc|gmt|akst|akdt|hst)\b",
    re.IGNORECASE,
)
# a lone region word that names the zone every core window was resolved in ("8:41 a.m.
# Eastern" on a phone read in Eastern time) says nothing the rows do not already read
_LONE_ZONE_TZ = {
    "eastern": "America/New_York",
    "et": "America/New_York",
    "central": "America/Chicago",
    "ct": "America/Chicago",
    "mountain": "America/Denver",
    "mt": "America/Denver",
    "pacific": "America/Los_Angeles",
    "pt": "America/Los_Angeles",
    "utc": "UTC",
    "gmt": "UTC",
}
_APP_WORD_RE = re.compile(
    r"\b(?:apps?|applications?|messaging|messenger|platforms?|services?|voip|internet|online|"
    r"wi-?fi|data)\b",
    re.IGNORECASE,
)
# "last" is never plain: "the last message", "PETROV last wrote" state that no later one
# exists (Claude review on #265); "the call lasted" is a length's word.
# "a second phone", "another number", "a different account": a party or a phone no check binds.
# "three minutes after a call", "shortly before": an act timed from another the checks do not
# read (a kept range's own words, "two days before the RAID", are blanked before this is read).
_UNPLAIN_PHRASES_RE = re.compile(
    r"\b(?:the\s+last|last\s+(?:message|text|call|time|one)|first|only|again|twice|never|not|"
    r"no(?!\s+(?:fewer|more|less)\s+than)|n['’]t|"
    r"second(?=[\s-]+(?:\w+[\s-]+){0,2}(?:phone|call|message|text|number|account|line|"
    rf"device|time|handset|sim)s?\b)|second(?={_CALL_NOUN_RUN})|"
    # "a second, telephone call", "their second (WhatsApp) call": an ordinal after an article or
    # a possessive states an earlier one, whatever follows it (a tested length "lasted a
    # second" is blanked before this is read; Claude review on #279)
    r"(?:a|the|his|her|their|its|my|your|our)[\s-]+second\b|"
    r"(?<!each\s)other|(?<!one\s)another|different|new|"
    # "texted REYES his phone number": what the message held, or a number no check binds
    # (Claude review on #265)
    r"(?:his|her|their|its|my|your|our)\s+(?:own\s+)?(?:(?:phone|cell|mobile|telephone|work|"
    r"personal|other|contact)\s+)?(?:numbers?|phones?|cells?|mobiles?|lines?|accounts?|handles?|"
    r"usernames?|ids?|devices?)|"
    # "sent @northstar a phone number", "texted REYES the account number", "a date and a time":
    # what the message held, which no check reads (Claude review on #265)
    r"(?:sent|send|sends|sending|texted|text|texts|texting|messaged|gave|give|gives|giving|"
    r"shared|forwarded|provided)\s+(?:@?[\w.-]+\s+)?(?:a|an|the|some)\s+(?:(?:phone|cell|"
    r"mobile|telephone|account|bank|contact|new)\s+)?(?:numbers?|usernames?|accounts?|names?|"
    r"handles?|ids?|identifiers?|dates?|times?|address(?:es)?|phones?)|"
    # "13 messages each day", "a message a day", "in one day": a rate or a single day, which a
    # count over a whole range does not read (Claude review on #265)
    r"(?:each|every|per|a|an|one|a\s+single|in\s+(?:a|an|one|a\s+single))\s+(?:day|week|month|"
    r"night|morning|afternoon|evening|weekday|weekend)|(?:each|every|per)\s+(?:hour|minute)|"
    r"(?:seconds?|minutes?|hours?|days?|moments?|shortly|soon|just|right|immediately)\s+"
    r"(?:after|before|later|earlier|prior)|"
    # "after a Telegram call", "during the call", "before their conversation": an act timed
    # from another act no check reads (Claude review on #265)
    r"(?:after|before|during|following|while)\s+(?:(?:a|an|the|their|his|her|its|that|this|"
    r"another|one)\s+)?(?:\S+\s+){0,2}?(?:calls?|messages?|texts?|chats?|conversations?|"
    r"meetings?|exchanges?)|"
    # "PETROV and @northstar each wrote": one act per party, which one sender row never reads
    # ("each other" is read apart; Claude review on #265)
    r"each(?!\s+other\b))\b",
    re.IGNORECASE,
)
# "PETROV was sent a message by @northstar", "REYES was texted by PETROV": the party written
# first is the one the message went to, which a sender row never reads; "the message was sent
# by PETROV" and "was sent to" are the message's own words (Claude review on #265)
_PASSIVE_TO_RE = re.compile(
    # "sent" with an object after it ("was sent a message"), not a preposition or the end of
    # the words ("was sent at 9:05 a.m." with its range blanked)
    r"\b(?:was|were|is|are|be|been|being|get|gets|got|getting)\s+(?:(?:sent|e-?mailed)\s+"
    r"(?!(?:by|to|from|on|at|via|over|using|through|in|with|during|before|after|around|about|"
    r"between|within|into|onto|for|as|and|or|but)\b)(?=[^\W\d_])|(?:texted|messaged|told|"
    r"asked|called|phoned|rung|dialed|dialled|contacted|pinged|dm(?:'|’)?ed)\b)",
    re.IGNORECASE,
)
# A message "reading" or "that read" its quoted words: the words the record holds, not an act
# of reading it.
# "a message that read: ..." names the words, not anyone reading them; "PETROV read: ..." is
# a person's act and stays a word no check reads (CodeRabbit on #265).
# "a message reading: ..." the same; "@northstar was reading it" is an act (Claude review on
# #265).
_READ_QUOTE_RE = re.compile(
    r"\b(?:(?:that|which)\s+read|reading)\s*[,:]?\s*(?=[\"“‘'])", re.IGNORECASE
)
# A reply is a message the checks read only when the claim quotes it: 'REYES replied "ok"',
# 'REYES replied to PETROV's message: "ok"'. ', and REYES replied' after the one quoted
# message states a second message no row tests, so its words stay unread (CodeRabbit on #265).
_REPLY_QUOTED_RE = re.compile(
    r"\b(?:replied|reply|replies|replying|responded|respond|responds|answered|answers?|back)\b"
    r"(?=(?:(?!,\s*(?:and|but|then)\b|[.!?]\s+(?-i:[A-Z]))[^\"“”;])*?[\"“])",
    re.IGNORECASE,
)
# "the records show", "the account displayed as", "a display name": where the records are and
# how an account is shown, not anyone showing or displaying anything; "the two" is both parties.
_RECORDS_SAY_RE = re.compile(
    r"\b(?:records?|logs?|data|extraction|reports?|phone|device)\s+(?:also\s+)?"
    r"(?:shows?|showed)\b|\bdisplay(?:ed)?\s+(?:as|names?)\b|"
    # "and the two spoke": both parties, not a count
    r"\bthe\s+two\b(?!\s+(?:of\s+)?(?:messages?|calls?|texts?|times?|chats?))",
    re.IGNORECASE,
)
# "seven text messages, all recorded on the KYOCERA": where the records are, not who sent them.
_ALL_RECORDED_RE = re.compile(r"\ball\s+(?=(?:recorded|logged|stored|held|found)\b)", re.I)
# A verb that states one act of writing, sending or calling. Each such verb is its own act
# unless it leads, within one clause, to a quoted message another verb leads to as well
# ('texted REYES and asked: "..."' is one message), and a sender, time or call row tests one
# act: "PETROV wrote ..., and @northstar wrote to PETROV" or "called REYES before REYES called
# him" states a second act no row tests (Claude review on #265). "spoke" and "talked" are a
# call's words, read with it.
_ACT_VERB_RE = re.compile(
    r"\b(?:wrote|writes|sent|sends|texted|messaged|e-?mailed|told|tells|asked|asks|said|says|"
    r"called|phoned|dialed|dialled|rang|replied|responded|contacted|received|receives|placed)\b",
    re.IGNORECASE,
)
# From a verb to the quote it leads to, within one clause: no ", and", ", but", ", then", ";"
# or sentence end between them.
_LEADS_TO_QUOTE_RE = re.compile(
    r"(?:(?!,\s*(?:and|but|then)\b|;|[.!?]\s)[^\"“”])*?[\"“]", re.IGNORECASE
)
# What may stand between two verbs that lead to one quote when they share a subject, after
# the last "and", "but", "or" or comma: nothing, or an adverb ('texted REYES and then asked:
# "..."'). A name, a handle or a pronoun is a subject of its own, also before "then" ("and
# REYES then asked"; CodeRabbit on #265).
_SAME_SUBJECT_RE = re.compile(
    r"\s*(?:(?:then|also|later|first|just|immediately|quickly|soon|afterwards?)\s*)*", re.IGNORECASE
)


def _later_clause(gap: str) -> str:
    """The words between two verbs that belong to the later one: those after the last "and",
    "but", "or", comma or semicolon, or, with none of those, after the last "then". A relative
    or personal pronoun before that "then" starts a clause of its own ("texted REYES who then
    asked"; CodeRabbit on #265), so the whole gap is the later verb's."""
    parts = re.split(r"\b(?:and|but|or)\b|[,;]", gap, flags=re.IGNORECASE)
    if len(parts) > 1:
        return parts[-1]
    *before, after = re.split(r"\bthen\b", gap, flags=re.IGNORECASE)
    if before and _CLAUSE_PRONOUN_RE.search(" ".join(before)):
        return gap
    return after


# A pronoun that starts a clause with a subject of its own: "REYES who then asked". A word
# joined to a handle or an address is part of that account, not a pronoun ("texted @who then
# asked", "who@example.com", "example.com/who", "@north-who"), but a word after an address's
# closing bracket or a dash still is ("(https://example.com)—who then asked", "...)-who";
# CodeRabbit on #265). A hyphen joins an account only between word characters. Masking whole
# address matches hid that pronoun, since an address match runs on to the next space.
_CLAUSE_PRONOUN_RE = re.compile(
    r"(?<![@./:\w])(?<!\w-)(?:who|whom|whose|which|that|he|she|they|it|we|i|you)"
    r"(?![\w@/]|[.-]\w)",
    re.IGNORECASE,
)


# What may stand between a verb's subject and the verb: "PETROV and REYES both then wrote".
_BEFORE_VERB_RE = re.compile(
    r"(?:\s+|\b(?:both|each|all|together|jointly|then|also|later|first|just|again))$",
    re.IGNORECASE,
)


def _two_subjects(text: str, at: int, parties: list[tuple[int, int]]) -> bool:
    """True when the verb at `at` has two parties joined as its subject ("PETROV and
    @northstar wrote", "REYES & PETROV both wrote"), each a span of `parties` in `text`."""
    ends = {b: a for a, b in parties}
    head = text[:at]
    while (m := _BEFORE_VERB_RE.search(head)) is not None and m.group(0):
        head = head[: m.start()]
    first = ends.get(len(head))
    if first is None:
        return False
    joint = re.search(r"(?:\band|&|\bor|\bnor)\s*$", text[:first], re.IGNORECASE)
    return joint is not None and ends.get(len(text[: joint.start()].rstrip())) is not None


# A time of day code reads: "9 p.m.", "21:14", "noon", "midnight".
_CLOCK_WORD_RE = re.compile(r"\b(?:noon|midnight)\b", re.IGNORECASE)
_WORD_RE = re.compile(r"[^\W\d_]+(?:\.[^\W\d_]+)*(?:['’][^\W\d_]+)?", re.UNICODE)
# A number written in digits that no date, time, phone or year took: "one of 2 messages" is a
# count and "over 2 hours" a length, each plain only beside a kept row that tests it, as their
# spoken forms are (CodeRabbit on #265).
_NUMERAL_RE = re.compile(r"(?<![\w.,:/])\d+(?:[.,]\d+)?(?![\w:/]|[.,]\d)")
_UNIT_AFTER_RE = re.compile(r"\s*-?\s*(?:seconds?|minutes?|hours?|secs?|mins?|hrs?)\b", re.I)


def _blank(text: str, spans: Iterable[tuple[int, int]]) -> str:
    """The text with each span written as spaces, so later spans keep their places."""
    chars = list(text)
    for a, b in spans:
        chars[a:b] = " " * (b - a)
    return "".join(chars)


# "from @alex92's account", "on @northstar's phone", "REYES' phone": an account or phone
# written as a possessive of a handle or a name, which is blanked first, so only "'s account"
# is left; no check binds it (Claude review on #265)
_OWNED_RE = re.compile(
    r"['’]s?\s+(?:own\s+)?(?:(?:phone|cell|mobile|telephone|work|personal|other)\s+)?"
    r"(?:numbers?|phones?|cells?|mobiles?|lines?|accounts?|handles?|usernames?|ids?|devices?)\b",
    re.IGNORECASE,
)
# "messaged one another", "wrote to each other": messages both ways, read only by a count of
# both sides, and only by one that sets each_way ("both_ways"): a total between the two may
# all be one side's (Claude review and CodeRabbit on #265)
_EACH_OTHER_RE = re.compile(r"\b(?:each\s+other|one\s+another)\b", re.IGNORECASE)
# The call's own "connected", plain beside a tested length: the call (or "that", "which") is
# its subject, with or without "was"/"were" ("that was connected"; never "Reyes was
# connected", Claude review on #273), and a length or the clause's end comes right after
# it: "the call connected and lasted", "that connected, lasting", "which connected for two
# minutes". Read on the claim's words before any party is blanked (`connected_with_object`).
_OWN_CONNECTED_RE = re.compile(
    r"\b(?:call|calls|that|which)\s+(?:(?:was|were)\s+)?connected\b"
    r"(?=\s*(?:[.;:)]|$|and\s+lasted\b|,\s*(?:lasting|that\s+lasted)\b|for\b|lasting\b))",
    re.IGNORECASE,
)
_CONNECTED_RE = re.compile(r"\bconnected\b", re.IGNORECASE)


_BY_RE = re.compile(r"\bby\b", re.IGNORECASE)
_ID_CHAR_RE = re.compile(r"[\w.+@:/-]")


def _in_identifier(text: str, start: int, end: int) -> bool:
    """True when text[start:end] is part of one handle, address or id ("@connected",
    "connected@example.org", "live:connected", "connected.com"), read on the run of identifier
    marks around it. A parenthesis, comma or space ends the run, so "connected(@northstar"
    keeps "connected" outside the handle (CodeRabbit on #273)."""
    a, b = start, end
    while a > 0 and _ID_CHAR_RE.match(text[a - 1]):
        a -= 1
    while b < len(text) and _ID_CHAR_RE.match(text[b]):
        b += 1
    run = text[a:b].rstrip(".:")
    return (
        "@" in run
        or ":" in run
        or _WEB_ADDRESS_RE.fullmatch(run) is not None
        or re.search(r"\.(?:com|net|org|us|io)\b", run, re.IGNORECASE) is not None
    )


def connected_with_object(bare: str) -> bool:
    """True when the claim's words (unquoted, nothing blanked) write "connected" other than
    as the call's own: "PETROV connected REYES with SUBJECT-2", "Item 1 connected Marcus Reyes
    for two minutes". Someone put others on a call, which no row reads (Claude review on
    #273). The call's own "connected" with "by" anywhere after it names who connected it ("the
    call was connected for a minute by PETROV"), so it is not plain either (CodeRabbit on
    #273). A "connected" inside a handle or an address is an account, never the verb
    ("@connected"), but one written against a handle ("connected(@northstar") is still the
    verb (CodeRabbit on #273)."""
    own = {m.end() for m in _OWN_CONNECTED_RE.finditer(bare) if not _BY_RE.search(bare, m.end())}
    return any(
        m.end() not in own and not _in_identifier(bare, m.start(), m.end())
        for m in _CONNECTED_RE.finditer(bare)
    )


# Words that say which way a call went: "the call from Item 1 to DIAZ was placed", "PETROV
# called REYES", "an outgoing call". A time or length row on a call finds a call between the two
# parties whichever side placed it, so beside a call row with no row that reads the direction
# (`caller`) these words are a part no check reads, and the claim keeps the event an expert
# carries (claim extraction X6, case03 R009: a call placed the other way passed). The call
# words left plain then are the direction-free ones: "call", "spoke", "talked", "between",
# "with" (validation overseer, 2026-12-15: a closed list of what may stand, not of what may not).
_CALL_DIRECTION_WORDS = frozenset(
    "to from placed place places placing made make makes making outgoing incoming called "
    "calling phoned phoning dialed dialled rang contacted contacting answered".split()
)
# A side's own call ("ORLOV's call", "his call at 9:10 p.m.", "ORLOV's 9:05 p.m. phone call",
# up to five words of any kind between, none of them "call") or a call "by" a side says who
# placed it as well, and so does "whose call" ("ORLOV, whose call"; Claude duet on 628ede1);
# "their call" (both sides') and the phone's call log do not.
# A possessive is any "'s" or bare "'" (REYES' call) but a contraction (there's, it's), and
# one that ends its clause ("the call was REYES's"), or any possessive a punctuation mark or
# the end follows, wherever it stands ("A 9:05 p.m. call, ORLOV's, with DIAZ"; overseer probe
# on 8ba3c38). A call verb after a helper ("PETROV did
# call REYES") or right after a blanked side ("PETROV phones REYES") says who called too
# (Claude review on #312).
# words that may stand between a subject and its call verb: "whom Item 1 also phones"
_VERB_ADVERBS = (
    "also|then|later|again|often|frequently|regularly|routinely|repeatedly|usually|sometimes|"
    "always|never|still|too|just|only|first|next|typically|reportedly|allegedly|normally|"
    "generally|occasionally|constantly|soon|once|twice|really|actually|apparently"
)
# one word of a clause: no clause-ending mark (. ; : ! ?) but the dots of "a.m."/"p.m.", a
# decimal point or a clock's colon, so a side's possessive reads its call anywhere in the clause
# ("ORLOV's one late night Monday evening phone call", Claude duet on d5c08af, #312)
_CLAUSE_WORD = r"(?:[^\s.;:!?]|(?<=\b[ap])\.(?=m\b)|(?<=\b[ap]\.m)\.|(?<=\d)[.:](?=\d))+"
# Names the words that say who placed a call, for the reason an expert reads. It is not what
# holds a claim: beside a call row with no caller row, the closed list of sentence shapes
# (`_DIRECTION_FREE_SHAPES_RE`) holds any clause of no listed shape, possessive or not
# (Shayan's decision on #312, 2026-12-20; tests/test_call_direction_words.py runs the
# possessive built from parts with this pattern on and off).
_CALL_DIRECTION_PHRASE_RE = re.compile(
    r"(?<!\bthere)(?<!\bthat)(?<!\bit)(?<!\bhere)(?<!\bwhat)(?<!\bwho)(?<!\bwhere)(?<!\bhe)"
    r"(?<!\bshe)(?:['\u2019]s?|\b(?:his|her|its|my|your|our|whose))\s+"
    rf"(?:(?!calls?\b){_CLAUSE_WORD}\s+)*?"
    r"calls?\b"
    r"(?!\s+(?:log|logs|history|histories|list|lists|records?|details?)\b)|"
    # "who's call", "it's call": a contraction right before a call in its clause, with no
    # article or determiner between, is a misspelt "whose"/"its" (Claude duet on 76f98b2);
    # "it's a call", "who's the caller" stay contractions
    r"\b(?:who|it|there|that|here|what|where|he|she)['\u2019]s\s+"
    rf"(?:(?!(?:a|an|the|this|that|these|those|one|another|calls?)\b){_CLAUSE_WORD}\s+)*?"
    r"calls?\b(?!\s+(?:log|logs|history|histories|list|lists|records?|details?)\b)|"
    r"\b(?:was|were|is|are)\s*['\u2019]s?(?=\s*(?:[.,;:!?]|$))|"
    r"(?<!\bthere)(?<!\bthat)(?<!\bit)(?<!\bhere)(?<!\bwhat)(?<!\bwho)(?<!\bwhere)(?<!\bhe)"
    r"(?<!\bshe)['\u2019]s?(?=\s*[)\]]*\s*(?:[.,;:!?)\]\-\u2013\u2014]|$))|"
    r"\bcalls?\s+(?:(?!by\b)\S+\s+){0,5}?by\b"
    r"(?!\s+(?:phone|telephone|cell(?:ular)?|mobile|landline|voice|video)\b)|"
    r"\b(?:did|does|do|will|would|could|should|can|may|might|must|to|had|has|have)"
    r"(?:n['\u2019]t)?\s+(?:not\s+)?(?:call|phone|ring|dial|contact|reach)\b|"
    rf"(?:^|\s{{2,}})(?:(?:{_VERB_ADVERBS})\s+){{0,2}}(?:calls|phones|rings|dials)\b"
    r"(?!\s+(?:between|with|log|logs|history|records?|list)\b)|"
    # a call verb after a subject that is no side: "whom the user phones", "who they also
    # call", "DIAZ, whom she contacts" (validation overseer run 11 and Claude duet on 162406d,
    # #312); "which" and "that" are left out, as they also stand before a noun ("that call")
    rf"\b(?:who|whom|he|she|they|i|we|you|user|users|owner|owners)\s+"
    rf"(?:(?:{_VERB_ADVERBS})\s+){{0,2}}"
    r"(?:calls?|phones?|rings?|dials?|contacts?|texts?|messages?|dms?)\b"
    r"(?!\s+(?:log|logs|history|histories|list|lists|records?|details?|entry|entries)\b)",
    re.IGNORECASE,
)
# Words with "to", "from" or "made" that say no direction ("prior to 7:58 p.m.", "calls were
# made between them"): read as plain beside a call row (Claude review on #312).
# "for" before a length, with an approximation word between at most ("for about")
_FOR_BEFORE_LENGTH_RE = re.compile(
    r"\bfor\b(?=(?:\s+(?:about|approximately|approx\.?|around|roughly|nearly|almost|just|"
    r"over|under|only|some|circa|ca\.?))?\s*$)",
    re.IGNORECASE,
)
_DIRECTION_FREE_CALL_RE = re.compile(
    r"\b(?:prior|up|next|close|due|according)\s+to\b|"
    # "for" only before a length ("for about two minutes"); "a call for DIAZ" names who it
    # was for (Claude duet on be8aeb3, #312)
    r"\bfor\b(?=\s+(?:\S+\s+){0,3}?(?:seconds?|secs?|minutes?|mins?|hours?|hrs?)\b)|"
    r"\b(?:made|placed|logged|recorded)\b(?=\s+between\b)",
    re.IGNORECASE,
)


# "by" a side or a pronoun, "call(s) of" a side, or an arrow between two sides: who placed the
# call, said anywhere in the claim (Grok review on 3f4f197, #312). Each is read against where
# the claim writes a side, so "by phone", "by WhatsApp" and "a call of two minutes" stay plain.
_BY_PRONOUN_RE = re.compile(
    r"\bby\s+(?:him|his|her|them|me|us|you|it|whom|himself|herself)\b", re.IGNORECASE
)
# "by the phone number of ORLOV", "the call of the cell phone of ORLOV": a side's line stands
# for the side (Grok review on 3c3794a, #312)
_SIDE_LINE_OF = (
    r"(?:(?:the\s+)?(?:phone\s+number|cell\s*phone|mobile\s+phone|telephone|phone|mobile|"
    r"handset|device|line|number)\s+of\s+)?(?:the\s+)?"
)
_BY_RE_BEFORE = re.compile(rf"\bby\s+(?:the\s+)?{_SIDE_LINE_OF}\(?$", re.IGNORECASE)
_CALL_OF_BEFORE = re.compile(rf"\bcalls?\s+of\s+(?:the\s+)?{_SIDE_LINE_OF}\(?$", re.IGNORECASE)
_ARROW_RE = re.compile(
    r"\s*(?:->|=>|-->|<-|<=|<--|[\u2190-\u21ff\u27f5-\u27ff\u2794-\u27bf<>])\s*\(?"
)


def _call_placed_by(bare: str, sides: list[tuple[int, int]]) -> list[str]:
    """The words of a call claim that say who placed the call beside a side the claim names:
    "by" right before a side ("had been by ORLOV", "was one by Item 1") or a pronoun ("by
    him"), "call(s) of" right before a side ("the call of ORLOV with DIAZ"), and an arrow or
    "<"/">" between two sides ("ORLOV -> DIAZ", "ORLOV\u2192DIAZ"). Casefolded, once each."""
    out: list[str] = []
    # a side's span may hold the space or "(" before it (" (718) 555-0111") or the space after
    # it: read where its own characters start and end (Grok review on 3c3794a, #312)
    trimmed = [
        (st + len(bare[st:en]) - len(bare[st:en].lstrip(" \t(")), st + len(bare[st:en].rstrip()))
        for st, en in sides
    ]
    starts = sorted({st for st, en in trimmed if st < en})
    ends = {en for st, en in trimmed if st < en}
    for st in starts:
        before = bare[max(0, st - 40) : st]
        for rx, word in ((_BY_RE_BEFORE, "by"), (_CALL_OF_BEFORE, "call of")):
            if rx.search(before) and word not in out:
                out.append(word)
    if _BY_PRONOUN_RE.search(bare) and "by" not in out:
        out.append("by")
    for en in sorted(ends):
        m = _ARROW_RE.match(bare, en)
        if m and m.group(0).strip(" \t(") and any(st == m.end() for st in starts):
            w = m.group(0).strip(" \t(")
            if w not in out:
                out.append(w)
    return out


# The closed list of words that may stand in a call claim beside a call row with no caller row
# (validation overseer, 2026-12-15, after three Grok rounds on #312 each found new wordings that
# name a side): words that say when, how long, how many, which record or app, never who. Any
# other word ("by", "of", "his", "caller"), and any arrow, is a part no check reads, so the
# claim keeps an event an expert carries. "by phone" and "on/over the
# phone" are read as one form first. A word added to `_PLAIN_WORDS` later does not join this
# list on its own.
_CALL_FREE_WORDS = frozenset(
    "a a.m about account accounts after afternoon almost also am an and app application approx "
    "approximately apr april are around as at aug august be been before being between cdt cell "
    "cellular central chat circa communication communications contact contain contained "
    "contains cst ct date dates day daylight days dec december did do does during each early "
    "eastern edt either entries entry est et evening feb february friday gmt had half "
    "handle has have held hold holds hour hours hr hrs id identifier in is it its jan "
    "january jul july jun june late line local log logged logs mar march may mdt message "
    "messaged messaging messenger midnight min mins minute minutes mobile monday morning "
    "mountain mst mt name named names nearly night noon nov november number numbers oct october "
    "on one or over p.m pacific pdt phone platform pm prior pst pt quarter record "
    "recorded records roughly saturday sec second seconds secs send sending sends sent sep "
    "sept september service since standard sunday telephone text texted texting that the their "
    "them then these they this those thread through thursday till time tuesday under until user "
    "username users utc was wednesday were which who whom with write writes writing "
    "written wrote zone".split()
)
# The closed list of whole sentence shapes a call claim may take beside a call row with no
# caller row (validation overseer, 2026-12-20, after the Claude duet found possessive
# contractions on #312): the closed word list and the side rules above read words one at a
# time, and each review round found a new way to say who placed a call with words that are
# each on the list. A shape is the claim with each side (a person, account, number or the
# phone) written S, each named app A, a tested length L, a count N, and every time frame (its
# dates, times, weekdays, zones and their link words) taken out. A claim whose shape is not
# one of these keeps a part no check reads, whatever its words. Measured on the 279 replay
# claims that fill rows (2026-12-20): six reach this gate, all in these shapes, so the list
# moves none. The word and side rules stay underneath it.
_SHAPE_SIDE = r"(?:the )?S"
_SHAPE_COUNT = (
    r"(?:\d{1,4}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen"
    r"|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)"
)
_SHAPE_CALLS = rf"(?:a|{_SHAPE_COUNT}) (?:A )?(?:(?:phone|telephone) )?calls?"
_SHAPE_BY_PHONE = r"(?:by|on the) (?:phone|telephone)"
_DIRECTION_FREE_SHAPES_RE = re.compile(
    # "On dev:item1, PETROV and REYES had 3 Telegram calls": the phone whose records hold it
    rf"(?:on {_SHAPE_SIDE} (?:, )?)?(?:"
    + "|".join(
        (
            # "the TARGET PHONE had eight Telegram calls with SUBJECT-2", "ORLOV had a call
            # with DIAZ", "Item 1 logged a call with DIAZ"
            rf"{_SHAPE_SIDE} (?:had|logged) {_SHAPE_CALLS}"
            rf" (?:with {_SHAPE_SIDE}|between {_SHAPE_SIDE} and {_SHAPE_SIDE})",
            # "PETROV talked with REYES on their call"
            rf"{_SHAPE_SIDE} (?:spoke|talked) with {_SHAPE_SIDE}"
            rf"(?: {_SHAPE_BY_PHONE}| on their (?:(?:phone|telephone) )?call)?",
            # "ORLOV and DIAZ had a call (EDT); they spoke by telephone"
            rf"{_SHAPE_SIDE} and {_SHAPE_SIDE} had {_SHAPE_CALLS}"
            rf"(?: ; they spoke {_SHAPE_BY_PHONE})?",
            # "FERRO and OKAFOR spoke by phone", "ORLOV and DIAZ spoke on the phone"
            rf"{_SHAPE_SIDE} and {_SHAPE_SIDE} spoke {_SHAPE_BY_PHONE}",
            # "Marcus Reyes and PETROV were on a 90 second WhatsApp call", "... were on a call on
            # WhatsApp that connected for about one minute and 30 seconds"
            rf"{_SHAPE_SIDE} and {_SHAPE_SIDE} were on (?:a|{_SHAPE_COUNT}) (?:L )?(?:A )?"
            r"(?:(?:phone|telephone) )?calls?(?: on A)?(?: that (?:lasted|connected for|was "
            r"connected and lasted) (?:(?:about|approximately|around|roughly) )?L)?",
            # "On Item 1, a call with DIAZ (was logged)"
            rf"on {_SHAPE_SIDE} (?:, )?{_SHAPE_CALLS} with {_SHAPE_SIDE}(?: (?:was|were) logged)?",
            # "The call between ORLOV and DIAZ was ...", "The March 12, 2026 phone call between
            # FERRO and OKAFOR lasted about ten minutes"
            rf"the (?:A )?(?:(?:phone|telephone) )?calls? between {_SHAPE_SIDE} and {_SHAPE_SIDE}"
            r" (?:was|were|lasted (?:(?:about|approximately|around|roughly) )?L)",
        )
    )
    + ")"
)
# A time frame in a shape: times (T) and the words that lead into or join them only
_SHAPE_FRAME_LEAD = (
    r"(?:(?:on|at|between|from|approximately|about|around|roughly|circa|prior to|before|after"
    r"|since|until|till|through|during) )"
)
_SHAPE_FRAME_RE = re.compile(
    rf"{_SHAPE_FRAME_LEAD}*T(?: (?:(?:,|and|to|-|–|—|through|thru|until|till) )?"
    rf"{_SHAPE_FRAME_LEAD}*T)*"
)
# the words of a time frame no other rule names: a region's zone, "local time"
_SHAPE_ZONE_RE = re.compile(
    rf"{_ZONE}|{_CITY}|(?i:\b(?:(?:eastern|central|mountain|pacific)(?:\s+(?:standard|daylight))?"
    r"(?:\s+time)?|local\s+time|utc|gmt)\b)"
)
_SHAPE_WEEKDAY_RE = re.compile(rf"\b(?:{_WD_RE})\b", re.IGNORECASE)


def _call_shape(bare: str, typed: Iterable[tuple[int, int, str]]) -> str:
    """The claim as a sentence shape: each typed span (S a side, A a named app, L a tested
    length, T a date, time, weekday or zone; later spans win, and spans of one kind that
    overlap or touch are one) written as its letter, the rest in lower case with its
    punctuation apart, then every time frame taken out."""
    label: list[str | None] = [None] * len(bare)
    for a, b, kind in typed:
        label[a:b] = [kind] * (b - a)
    out: list[str] = []
    for i, ch in enumerate(bare):
        if label[i] is None:
            out.append(ch.casefold())
        elif i == 0 or label[i - 1] != label[i]:  # spans that overlap or touch are one
            out.append(f" {label[i]} ")
    shape = re.sub(r"([,;:()\[\]!?]|\.(?=\s|$))", r" \1 ", "".join(out))
    shape = re.sub(r"[(\[] T [)\]]", "T", " ".join(shape.split()))
    kept: list[str] = []
    for w in _SHAPE_FRAME_RE.sub("T", shape).split():
        if w == "T" or (w == "," and (not kept or kept[-1] in (",", ";"))):
            continue  # a time frame, and a comma it leaves at an edge or doubled
        if w in (";", ".") and kept and kept[-1] == ",":
            kept.pop()
        kept.append(w)
    while kept and kept[-1] in (",", "."):
        kept.pop()
    return " ".join(kept)


# The words that may stand right beside a side in a call claim beside a call row with no caller
# row (validation overseer probe on 0fa1047, #312): a word that only joins the two sides ("with",
# "and", "between"), names what the side is ("number", "account"), starts what the two did
# together ("spoke", "had"), or says how long the call ran ("lasted", "for"). A word between two
# sides is read as the first side's after-word and the second's before-word, so "ORLOV for DIAZ"
# still holds. "contact" before a side is the noun ("his WhatsApp contact REYES"): a verb
# "contact" needs a word after the first side, and that word holds. Any other word right before
# or after a side ("ORLOV did the phone call", "a call at DIAZ", "ORLOV then DIAZ") may say who
# placed or got the call, so the claim keeps a part no check reads. Punctuation, the claim's
# start or end, and a possessive ("'s") are neutral too. A structure, not a pattern list: a new
# verb beside a side is held without a fix.
_SIDE_LINK_BEFORE = frozenset(
    "with and between both or & account handle id identifier name named number user username "
    "accounts numbers users contact contacts".split()
)
_SIDE_LINK_AFTER = frozenset(
    "and with or & both had has have spoke speak speaks talked talk talks were was is are on at "
    "in during over around about lasted lasting lasts for".split()
)
# a device side is also named where its records are ("on Item 1", "the TARGET PHONE", "in the
# phone of"), and keeps records ("Item 1 logged", "the phone shows"); none says who placed a call
_DEVICE_LINK_BEFORE = frozenset("the on in of this same device phone handset item".split())
_DEVICE_LINK_AFTER = frozenset(
    "logged logs log recorded records record shows showed show lists listed contains contained "
    "stored holds held".split()
)
_SIDE_WORD_BEFORE_RE = re.compile(r"([\w&]+)$")
_SIDE_WORD_AFTER_RE = re.compile(r"^([\w&]+)")


def _zones_read(claim: str, raws: Collection[str]) -> list[tuple[int, int]]:
    """Where in the claim (`_nfc(claim)`'s offsets) `written_zone` applies a zone word to a
    core window, run as `_window` runs it, on the claim as written: the zone words inside the
    window's own words, and one the claim writes right after them. A window whose words give
    no zone, or more than one, reads none (Claude duet on 1af1b61 and 5557d06, #332)."""
    spans: list[tuple[int, int]] = []
    for raw in raws:
        try:
            if written_zone(raw, claim) is None:
                continue
        except Reject:
            continue
        spans += _written_zone_spans(raw, claim)
    return spans


def _weekday_zone_app_words(
    blanked: str,
    tests: Collection[str],
    read: Collection[tuple[int, int]] = (),
    judged: Collection[tuple[int, int]] = (),
) -> list[str]:
    """The weekdays, time zones and (beside a call row) app words in `blanked` (the claim's own
    words, kept ranges and read parts blanked) that no row reads (`_WEEKDAY_WORD_RE`). A word
    is freed only where a check reports reading it, never on a guess that one does (Arsh's
    whole-class rewrite on #332, after Claude duet rounds on a17aa71, 1af1b61, 2e4dc27 and
    5557d06): a weekday only at a span in `judged` (`_weekday_judgements` compared it with
    its date and found it right), a zone word only at a span in `read` (`_zones_read`:
    `written_zone` applied it to a core window). Every other weekday or zone stays a word."""
    out: list[str] = []
    for m in _WEEKDAY_WORD_RE.finditer(blanked):
        if m.span() not in judged:
            out.append(m.group(0).casefold())
    named = list(_ZONE_WORD_RE.finditer(blanked))
    lone = [
        m
        for m in _ZONE_LONE_WORD_RE.finditer(blanked)
        if not any(z.start() <= m.start() < z.end() for z in named)
    ]
    window_tz = {t[3:] for t in tests if t.startswith("tz:")}
    for m in named + lone:
        if m in lone and window_tz == {_LONE_ZONE_TZ.get(m.group(0).casefold())}:
            continue  # "8:41 a.m. Eastern" when every core window is in Eastern time
        if m in named and any(a <= m.start() and m.end() <= b for a, b in read):
            continue  # "11:40 p.m. EDT", "March 9, 2026 (UTC)": a zone a core window reads
        out.append(" ".join(m.group(0).casefold().split()))
    if "call" in tests and "app" not in tests:
        out += [m.group(0).casefold() for m in _APP_WORD_RE.finditer(blanked)]
    return out


def _unlinked_side_words(
    bare: str, sides: list[tuple[int, int]], devices: Collection[tuple[int, int]] = ()
) -> list[str]:
    """The words right beside a side that are not neutral links (`_SIDE_LINK_BEFORE/AFTER`).
    A device side ("Item 1", "the TARGET PHONE") is a side too, with its own neutral words
    (`_DEVICE_LINK_BEFORE/AFTER`): "whom Item 1 also phones" holds, "the TARGET PHONE logged
    four calls" does not (Claude duet on 162406d, #312)."""
    found: list[str] = []
    inside = [*sides, *devices]
    for st, en in inside:
        device = (st, en) in devices
        before = bare[:st].rstrip()
        # another side right before ("+1 212 555 0122 ORLOV") is the same side written twice
        if before and not any(a <= len(before) - 1 < b for a, b in inside):
            m = _SIDE_WORD_BEFORE_RE.search(before)
            w = m.group(1).casefold() if m is not None else ""
            if w and w not in _SIDE_LINK_BEFORE and not (device and w in _DEVICE_LINK_BEFORE):
                found.append(w)
        rest = bare[en:]
        after = rest.lstrip()
        start = en + len(rest) - len(after)
        if after and not any(a <= start < b for a, b in inside):
            m = _SIDE_WORD_AFTER_RE.search(after)
            w = m.group(1).casefold() if m is not None else ""
            if w and w not in _SIDE_LINK_AFTER and not (device and w in _DEVICE_LINK_AFTER):
                found.append(w)
    return found


# A message's verbs ("ORLOV sent DIAZ a call", "texted"): read only beside a row that reads
# messages ("message" in `tests`); beside call rows alone they are words no check reads,
# whatever they point at (overseer probe on 5eb8860, #312).
_MESSAGE_ACT_WORDS = frozenset(
    "send sends sending sent texted texting messaged wrote write writes writing written".split()
)
_MESSAGE_ACT_RE = re.compile(
    rf"\b(?:{'|'.join(sorted(_MESSAGE_ACT_WORDS, key=len, reverse=True))})\b", re.IGNORECASE
)
_DIRECTION_FREE_FORM_RE = re.compile(
    r"\bby\s+(?:tele)?phone\b|\b(?:on|over)\s+the\s+(?:tele)?phone\b", re.IGNORECASE
)
# a symbol that points from one side to the other: an arrow, "<", ">", a guillemet
_SIDE_SYMBOL_RE = re.compile(r"[<>\u2190-\u21ff\u27f5-\u27ff\u2794-\u27bf\u00ab\u00bb]")


# an apostrophe-like mark after a word, before "s", a space, closing punctuation or the end:
# a left quote, acute accent, backtick, prime, fullwidth or modifier apostrophe written as one
_APOSTROPHE_LIKE_RE = re.compile(
    r"(?<=\w)[\u2018\u2019\u00b4\u0060\u2032\uff07\u02bc\u02b9](?=s\b|[\s.,;:!?)\]]|$)"
)


def _apostrophes(text: str) -> str:
    """`text` with each apostrophe-like mark after a word as "'" (same length)."""
    return _APOSTROPHE_LIKE_RE.sub("'", text)


def plain_tokens(words: str, phrases: str | None = None, tests: Iterable[str] = ()) -> list[str]:
    """The words of `words` that `_PLAIN_WORDS` does not hold, casefolded, in order, once each,
    and the words of `_GATED_WORDS` under any key not in `tests`. A possessive "'s" is read off
    its word; a phrase of `_UNPLAIN_PHRASES_RE` is never plain, read in `phrases` (the same
    text before app names were blanked: "a second phone" on a case with an app called "Phone")
    when given."""
    tests = frozenset(tests)
    words = _apostrophes(words)
    phrases = _apostrophes(phrases) if phrases is not None else None
    plain = _PLAIN_WORDS.union(*(_GATED_WORDS[t] for t in tests if t in _GATED_WORDS))
    if "call" in tests and "direction" not in tests:
        gated = set().union(*(_GATED_WORDS[t] for t in tests if t in _GATED_WORDS))
        plain = (plain & (_CALL_FREE_WORDS | gated)) - _CALL_DIRECTION_WORDS
        if "message" not in tests:
            plain -= _MESSAGE_ACT_WORDS
        # only the closed list of direction-free forms may stand beside a call row with no
        # caller row: "by phone" and "on/over the phone" are blanked as such; any other "by",
        # "of", pronoun, party noun or symbol is read as possibly naming a side (overseer)
        src = phrases if phrases is not None and len(phrases) == len(words) else words
        spans = [m.span() for m in _DIRECTION_FREE_FORM_RE.finditer(src)]
        words = _blank(words, spans)
        if phrases is not None:
            phrases = _blank(
                phrases,
                spans
                if src is phrases
                else [m.span() for m in _DIRECTION_FREE_FORM_RE.finditer(phrases)],
            )
        sym = [
            m.group(0) for m in _SIDE_SYMBOL_RE.finditer(phrases if phrases is not None else words)
        ]
    out: list[str] = []
    never = [_EACH_OTHER_RE, _UNPLAIN_PHRASES_RE, _OWNED_RE, _PASSIVE_TO_RE]
    if "both_ways" in tests:
        never.remove(_EACH_OTHER_RE)
    if "direction" in tests:
        never.remove(_PASSIVE_TO_RE)
    elif "call" in tests:
        never.append(_CALL_DIRECTION_PHRASE_RE)
        words = _blank(words, [m.span() for m in _DIRECTION_FREE_CALL_RE.finditer(words)])
        if phrases is not None:
            phrases = _blank(phrases, [m.span() for m in _DIRECTION_FREE_CALL_RE.finditer(phrases)])
    rest = words
    # `phrases` blanks at its own offsets only when it is `words` before blanking (same
    # length); otherwise its phrases are still reported, and only `words`' own are blanked
    same = phrases is not None and len(phrases) == len(words)
    for rx in never:
        # blank only what is reported, where it is read: "his last WhatsApp call" is a phrase
        # only once the app is blanked, so its words stay for the word check ("last") and are
        # never dropped unreported (Claude review on #279)
        texts = [phrases] if same else [words] if phrases is None else [phrases, words]
        for text in texts:
            for m in rx.finditer(text):
                w = " ".join(m.group(0).casefold().split())
                if w not in out:
                    out.append(w)
                if same or text is words:
                    rest = rest[: m.start()] + " " * (m.end() - m.start()) + rest[m.end() :]
    for m in _NUMERAL_RE.finditer(rest):
        gate = "length" if _UNIT_AFTER_RE.match(rest, m.end()) else "count"
        if gate not in tests and m.group(0) not in out:
            out.append(m.group(0))
    if "call" in tests and "direction" not in tests:
        for w in sym:
            if w not in out:
                out.append(w)
    for m in _WORD_RE.finditer(rest):
        w = m.group(0).casefold()
        w = re.sub(r"'s$", "", w).rstrip(".")
        if w and w not in plain and w not in out:
            out.append(w)
    return out


# ---------------------------------------------------------------- the filler


@dataclass(frozen=True)
class _Longer:
    """A call a little longer than the claim's length: the reason that names it, and its id."""

    reason: str
    records: list[str]


class LocalAssumptionFiller:
    """A Filler for TemplateAssumptionBuilder, backed by a local JsonModel."""

    def __init__(
        self,
        model: JsonModel,
        conn: sqlite3.Connection,
        *,
        template: str | None = None,
        prompts_dir: Path = PROMPTS_DIR,
        recorder: CallRecorder | None = None,
    ) -> None:
        self.model = model
        self.conn = conn
        self.template = template if template is not None else load_prompt(PROMPT_FILE, prompts_dir)
        missing = PLACEHOLDERS - required_placeholders(self.template)
        if missing:
            raise ValueError(f"assumptions prompt lacks placeholders: {sorted(missing)}")
        self.prompt_version = prompt_version(self.template)
        self.recorder = recorder if recorder is not None else CallRecorder()
        self.model_runs: tuple[ModelRun, ...] = ()
        self.drops: list[FillerDrop] = []
        self._case_events: list[case_events.CaseEvent] | None = None
        self._data: CaseData | None = None
        self._services_on: dict[str, frozenset[str]] = {}

    # -- case vocabulary, read once

    @property
    def data(self) -> CaseData:
        if self._data is None:
            self._data = CaseData(self.conn)
        return self._data

    def channels(self) -> list[str]:
        apps = {a.app for a in self.data.accounts.values()}
        apps |= {r[0] for r in self.conn.execute("SELECT DISTINCT app FROM threads")}
        return sorted(apps | {"call"}, key=str.lower)

    def paragraph_text(self, claim: Claim) -> str:
        """The claim's whole paragraph, every page part of it (core/ingest/govdoc.whole_text):
        a claim from a paragraph across a page break is stored on its first part, and reading
        that part alone could find another date's year (filler 19)."""
        from core.ingest.govdoc import whole_text

        return whole_text(self.conn, claim.paragraph_id) or ""

    # -- Filler

    def __call__(self, claim: Claim, allowed: list[Template]) -> list[Proposal]:
        """The model's fills as code kept them, then a row for each date the claim writes with
        the wrong weekday (filler 28). Such a date is read by no other row: its ranges are
        still refused, and the claim stays not tested when nothing else is left."""
        got = self._fill(claim, allowed)
        if "claim_date" not in {t.id for t in allowed}:
            return got
        return [*got, *(_date_row(raw, day) for raw, day in wrong_dates(claim.text))]

    def _fill(self, claim: Claim, allowed: list[Template]) -> list[Proposal]:
        allowed_ids = {t.id for t in allowed}
        offered = [t for t in allowed if t.id not in CODE_ONLY_TEMPLATES]  # the model's to fill
        run_id = model_run_id(self.model)
        if run_id is None:
            self._drop(claim, None, "model has no run id", None)
            return []
        para = self.paragraph_text(claim)
        channels = self.channels()
        prompt = fill_prompt(
            self.template,
            {
                "claim": claim.text,
                "paragraph": para or "(paragraph not available)",
                "templates": "\n".join(
                    f"- {t.id}: {TEMPLATE_HELP.get(t.id, t.id)}"
                    for t in sorted(offered, key=lambda t: t.id)
                ),
                "channels": ", ".join(channels),
            },
        )
        schema = fill_schema({t.id for t in offered}, channels)
        try:
            items, call = run_json_call(
                self.model, self.recorder, run_id, (claim.id,), prompt, schema, _validate_list
            )
        except BadModelOutput as e:
            self._drop(claim, None, e.reason, e.call.id if e.call else None)
            return []

        # "on or about March 13" is set aside here, once, for every reader below (`about_a_day`)
        text, near = about_a_day.plain(claim.text, _unquoted(claim.text))
        if near:
            claim = claim.model_copy(update={"text": text})
            para, _ = about_a_day.plain(para, _unquoted(para))
        out: list[Proposal] = []
        events: list[_ProposalOut] = []  # the model's event items, as it gave them
        for i, item in enumerate(items):
            try:
                p = _ProposalOut.model_validate(item)
                if p.template_id not in allowed_ids:
                    raise Reject(f"template {p.template_id!r} is not allowed for this claim")
                p = _set_aside(p, near)
                p, note = unquoted_time_quote(claim.text, p)
                if note:
                    self._drop(claim, i, note, call.id)
                if p.template_id == "event":
                    events.append(p)
                out.append(self._resolve(claim, para, p))
            except ValidationError as e:
                self._drop(claim, i, f"wrong shape: {e.error_count()} errors", call.id)
            except Reject as e:
                self._drop(claim, i, str(e), call.id)

        out = self._exchange_from_event(claim, para, out, events, allowed_ids, call.id)
        out = self.code_fills(claim, para, self._shaped(claim, out, call.id), allowed_ids, call.id)
        gap = self.gap(claim, out)
        if gap:
            self._drop(claim, None, f"{gap}; the claim stays unproven", call.id)
            return []
        out = [_with_loose_words(p, _unquoted(_flat(_nfc(claim.text)))) for p in out]
        if near:
            out = [_put_back(p, near) for p in out]
            if any(_is_near(p) and p.template_id not in about_a_day.TEMPLATES for p in out):
                # no contact "on or about March 13" would fall to a record on the next day
                reason = "the claim's date is approximate, and no check reads this from one"
                self._drop(claim, None, f"{reason}; the claim stays unproven", call.id)
                return []
        if longer := self._a_little_longer(claim, out):
            why = f"{longer.reason}; the claim stays unproven"
            self._drop(claim, None, why, call.id, longer.records)
            return []
        if spoken := self.maybe_spoken(claim, out):
            why = f"{spoken.reason}; the claim stays unproven"
            self._drop(claim, None, why, call.id, spoken.records)
            return []
        return out

    def _left_over(
        self, claim: Claim, out: list[Proposal], allowed_ids: set[str], para: str = ""
    ) -> list[Proposal]:
        """The rows, once every word of the claim is read by one (`whole_claim`). Raises Reject
        where a word no row read turns the claim's truth, or where a check fails while such a
        word is unread; a word that does neither gets the claim an event, which only an expert
        carries (`_add_unread_event`)."""
        rows = [
            p for p in out if p.is_core and isinstance(p.params, Mapping) and _tested(p.template_id)
        ]
        if not rows or self.gap(claim, out):
            return out  # nothing code could decide, or a gap refuses them with its own reason
        text = _apostrophes(_unquoted(_flat(_nfc(claim.text))))
        if any(p.template_id == "meaning" for p in out) and (m := _MEANS_RE.search(text)):
            text = text[: m.start()]  # what the words meant is the expert's to accept
        read = self._read_words(claim, text, rows, out)
        if "call" in read.tests and "message" not in read.tests:
            out = self._answered(claim, text, out, read)
        left = whole_claim.left_over(text, read, self.channels())
        fails = bool(left or read.unheld or read.on_fail) and self._fails(claim, rows)
        if fails and (unread := (*left.turns, *left.others, *read.on_fail)):
            raise Reject(f"{NOT_READ}{_listed(unread)}")
        self._other_ranges(claim, text, rows, _stated_years(claim.text, para))
        carried = any(p.is_core and not _tested(p.template_id) for p in out)
        if claim.claim_type not in _CHECKED_TYPES:
            return out  # never decided for the claim without a reviewer
        # an event leaves words to the expert, but no expert is shown that a count or a denial was
        # read as another claim's
        turned_round = left.denies or {"count", "absence"} & read.tests
        # who a message went to is one more thing it states: a row that finds it was never sent is
        # right without it, and one that finds it says nothing of who got it
        turns = left.turns if fails else (*left.turns, *read.unheld)
        if "absence" in read.tests and not fails:
            turns += left.guessed
        if turns and (not carried or turned_round):
            raise Reject(f"{NOT_READ}{_listed(turns)}")
        unread = left.narrows + left.others + left.asides
        alone = "message" in read.tests and not fails and not carried
        if alone and (said := whole_claim.replies(text)) and not self._replies(claim, rows):
            unread += said  # nothing before it shows that it was a reply
        if carried or not unread or fails and unread == left.asides:
            return out
        if "event" not in allowed_ids:
            raise Reject(f"{NOT_READ}{_listed(unread)}")
        return [*out, self._unread_event(out)]

    def _replies(self, claim: Claim, rows: list[Proposal]) -> bool:
        """Whether a message these rows find follows one from the other side: in the same
        conversation, in the 24 hours before it, from another account, and from a party the rows
        name where they name one beside the writer."""
        for p in rows:
            if p.template_id not in ("sender", "record_time"):
                continue
            try:
                row = from_proposal(claim.id, p)
            except ValueError:  # the builder refuses it too, with its own reason
                continue
            named = [
                self.data.account_ids(x.keys)
                for q in rows
                if isinstance(q.params, Mapping) and q.template_id in ("sender", "record_time")
                for x in parties(self.data, from_proposal(claim.id, q).params)
            ]
            ids = {i for r in run_checks(row, self.conn) for i in r.record_ids}
            for i in sorted(ids):
                got = self.conn.execute(
                    "SELECT thread_id, sender_account_id, ts_utc FROM messages WHERE id = ?", (i,)
                ).fetchone()
                if got is None or got[1] is None or (at := _ts(got[2])) is None:
                    continue
                wrote = set().union(*(a for a in named if got[1] in a), {got[1]})
                others = set().union(*(a for a in named if got[1] not in a))
                for sender, when in self.conn.execute(
                    "SELECT m.sender_account_id, m.ts_utc FROM messages m WHERE m.thread_id = ?"  # noqa: S608
                    " AND m.id != ? AND m.ts_utc IS NOT NULL AND m.sender_account_id IS NOT NULL"
                    f" AND {NOT_COPY}",
                    (got[0], i),
                ):
                    if sender in wrote or others and sender not in others:
                        continue
                    first = _ts(when)
                    if first is not None and at - timedelta(days=1) <= first < at:
                        return True
        return False

    def _outcome(self, claim: Claim, row: Proposal) -> CheckOutcome | None:
        return self._rows_outcome(claim.id, row)

    def _rows_outcome(self, claim_id: str, row: Proposal) -> CheckOutcome | None:
        """What a row's checks find: a failure, a pass of every one, or None for neither."""
        try:
            results = run_checks(from_proposal(claim_id, row), self.conn)
        except ValueError:  # the builder refuses it too, with its own reason
            return None
        if any(r.outcome is CheckOutcome.FAIL for r in results):
            return CheckOutcome.FAIL
        passed = bool(results) and all(r.outcome is CheckOutcome.PASS for r in results)
        return CheckOutcome.PASS if passed else None

    def _other_ranges(self, claim: Claim, text: str, rows: list[Proposal], years: set[int]) -> None:
        """Raises Reject where a row passes on one range the claim's words may mean and fails on
        another: "since March 12" with that day's record or without it, "before March 12" when
        nobody stated where the search began, "at about 9:00 p.m." and a record at 9:12, "March
        12" with no year (`range_words.Held.others`)."""
        for p in rows:
            w = p.params.get("window")
            if w is None or p.template_id == "weekday_date":
                continue
            held = self._range_held(text, p, w)
            # the document states another year too, whether the phones hold records of it or not:
            # no year is chosen
            tz = ZoneInfo(w.tz)
            read_in = {
                t.astimezone(tz).year for t in (w.start_utc, w.end_utc - timedelta(seconds=1))
            }
            if held.no_year and years - read_in:
                spans = (text[slice(*x)].strip() for x in held.no_year)
                raise Reject(f"{NOT_READ}{_listed([*dict.fromkeys(spans)])}")
            ranges = [
                (span, *(t.replace(tzinfo=tz).astimezone(UTC) for t in (a, b)), edge)
                for span, a, b, edge in held.others
            ]
            found = self._outcome(claim, p) if ranges or held.no_year else None
            if found is None:
                continue
            edges = self._record_edges([]) if held.no_year else None
            for span in held.no_year:
                for n in (-1, 1):
                    a, b = (_years_on(t.astimezone(tz), n) for t in (w.start_utc, w.end_utc))
                    if edges is None or edges[0] > b or a > edges[1]:
                        continue  # no record of the phones is from that year's day
                    if found is CheckOutcome.PASS and p.template_id != "no_contact":
                        if a.year in years:  # "December 30 to January 2", in either year
                            raise Reject(f"{NOT_READ}{_listed([text[slice(*span)].strip()])}")
                        continue
                    ranges.append((span, a.astimezone(UTC), b.astimezone(UTC), ""))
            for span, a, b, edge in ranges:
                words = _listed([text[slice(*span)].strip()])
                why = f"{ON_THE_EDGE.format(edge)}{words}" if edge else f"{MANY_RANGES}{words}"
                if a > b:  # "no contact since March 12", the day of the last record there is
                    if found is CheckOutcome.FAIL and p.template_id == "no_contact":
                        raise Reject(why)
                    continue
                other = replace(
                    p,
                    params={
                        **p.params,
                        "window": w.model_copy(update={"start_utc": a, "end_utc": b}),
                    },
                )
                then = self._outcome(claim, other)
                # a pass on a wider range may lie past the log's end, or meet a second record
                wider = a <= w.start_utc and b >= w.end_utc
                loose = found is CheckOutcome.PASS and (wider or p.template_id == "no_contact")
                if then is CheckOutcome.FAIL if loose else then is not found:
                    raise Reject(why)

    def _range_held(self, text: str, p: Proposal, w: TimeWindow) -> range_words.Held:
        w = loose_time.marked(w, text)
        absent = p.template_id == "no_contact"
        if (
            (it := loose_time.read(w.raw))
            and not it.is_open
            and p.template_id in loose_time.TEMPLATES
        ):
            # the checks themselves try each reading of "shortly after 9 p.m."
            if (said := loose_time.read(text)) and said.kind == it.kind:
                got = range_words.loose(text, w, _DATE_TIMES, (said.start, said.end))
                if got is not None:
                    return got
        first = whole_claim.FIRST_CONTACT_RE.search(text) if absent else None
        return range_words.held(
            text, w, _DATE_TIMES, self._tied_days(text), until=first is not None, absent=absent
        )

    def _answered(
        self, claim: Claim, text: str, out: list[Proposal], read: whole_claim.Read
    ) -> list[Proposal]:
        """The rows, their call's time row asking for an answered call where the claim says the two
        spoke on it: a missed call or a voicemail in that time shows no such thing. Raises Reject
        when the log holds a call there and none it shows answered."""
        if {"length", "answered", "absence"} & read.tests:
            return out
        if not whole_claim.says_they_spoke(text):
            return out
        timed = [
            i
            for i, p in enumerate(out)
            if p.is_core
            and p.template_id == "record_time"
            and isinstance(p.params, Mapping)
            and not p.params.get("quoted_text")
        ]
        if not timed or self._fails(claim, [out[i] for i in timed]):
            return out  # no call there at all
        apps = {str(c).strip() for i in timed for c in out[i].params.get("channels") or ()}
        named = sorted(a for a in apps if a.casefold() != CALL_CHANNEL)
        on = f"{' or '.join(named)} " if named else ""  # "had a WhatsApp call"
        made = [
            replace(p, params={**p.params, "duration_s": ANSWERED_S}) if i in timed else p
            for i, p in enumerate(out)
        ]
        if not all(self._passes(claim, made[i]) for i in timed):
            raise Reject(NOT_ANSWERED.format(on))
        for i in timed:
            ids = {
                x
                for r in run_checks(from_proposal(claim.id, made[i]), self.conn)
                for x in r.record_ids
            }
            if ids and self._voicemails(ids) == len(ids):
                raise Reject(NOT_ANSWERED.format(on))  # its length is the recording's, not a talk's
        read.tests.add("spoke")
        return made

    def _a_little_longer(self, claim: Claim, out: list[Proposal]) -> _Longer | None:
        """Why no row may contradict a length the claim gives in hours or halves of one: a call up
        to a quarter longer is there, and "an hour" may be said of it. None where no such length
        fails, or where no such call is there."""
        text = _apostrophes(_unquoted(_flat(_nfc(claim.text))))
        for p in out:
            d = p.params.get("duration_s") if isinstance(p.params, Mapping) else None
            if not d or tuple(d) == ANSWERED_S or not self._fails(claim, [p]):
                continue
            low, high = d
            said = [
                text[a:b]
                for a, b in _tested_lengths_in(text, {(low, high)})[0]
                if re.search(r"(?i)hours?\b|\bhrs?\b", text[a:b])
            ]
            if not said or high != low + 59:
                continue
            longer = replace(p, params={**p.params, "duration_s": (low, round(low * 1.25))})
            try:
                results = run_checks(from_proposal(claim.id, longer), self.conn)
            except ValueError:  # the builder refuses it too, with its own reason
                continue
            if any(r.outcome is CheckOutcome.FAIL for r in results):
                continue
            calls = []
            for i in sorted({i for r in results for i in r.record_ids}):
                row = self.conn.execute(
                    "SELECT duration_s FROM calls WHERE id = ?", (i,)
                ).fetchone()
                if row and row[0] is not None and high < row[0] <= round(low * 1.25):
                    calls.append((i, row[0]))
            if calls:
                listed = ", ".join(f"{i} ({n} s)" for i, n in calls)
                return _Longer(LONGER.format(said[0], listed), [i for i, _ in calls])
        return None

    def _voicemails(self, ids: set[str]) -> int:
        """How many of these calls the log says were voicemails."""
        if not self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'call_kinds'"
        ).fetchone():
            return 0  # a case made before schema 0.10.0
        (n,) = self.conn.execute(
            "SELECT COUNT(*) FROM call_kinds WHERE kind = 'voicemail'"
            " AND call_id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(ids)),),
        ).fetchone()
        return int(n)

    def _passes(self, claim: Claim, row: Proposal) -> bool:
        results = run_checks(from_proposal(claim.id, row), self.conn)
        return bool(results) and all(r.outcome is CheckOutcome.PASS for r in results)

    def _fails(self, claim: Claim, rows: list[Proposal]) -> bool:
        """Whether a check of these rows fails, which would make the claim CONTRADICTED."""
        for p in rows:
            try:
                row = from_proposal(claim.id, p)
            except ValueError:  # the builder refuses it too, with its own reason
                continue
            if any(r.outcome is CheckOutcome.FAIL for r in run_checks(row, self.conn)):
                return True
        return False

    def _read_words(
        self, claim: Claim, text: str, rows: list[Proposal], proposals: list[Proposal]
    ) -> whole_claim.Read:
        """What the rows test, and where the claim's text writes it."""
        read = whole_claim.Read()
        for p in rows:
            self._read_row(text, p, read)
        lengths = {tuple(d) for p in rows if (d := p.params.get("duration_s"))}
        if lengths:
            for st, en in _tested_lengths_in(text, lengths)[0]:
                lead = _LEAD_BEFORE_RE.search(text[:st])
                read.used.append((lead.start() if lead else st, en))
        apps = {str(c).strip().casefold() for p in rows for c in p.params.get("channels") or ()} - {
            CALL_CHANNEL
        }
        read.parties = self._parties_read(text, rows, proposals, apps)
        self._phones_used(text, rows, proposals, read)
        owners = {d: person for _, d, person, status in self.data.stipulations
                  if status == "confirmed"}  # fmt: skip
        try:
            read.people = [
                (pid, sp) for pid, spans in self._person_spans(text).items() for sp in spans
            ]
        except Reject:
            pass
        read.people += [(owners.get(d, d), (st, en)) for d, st, en in self._phone_spans(text)]
        read.used += read.parties
        apps_from = len(read.used)
        for n in sorted(apps):
            for w in (n, *APP_ALIASES.get(n, ()), *CHANNEL_WORDS.get(n, ())):
                read.used += self._app_mentions(text, w)
        for (_, a), (b, _) in pairwise(sorted(set(read.used[apps_from:]))):
            if m := re.fullmatch(r"\s*,?\s*(or)\s+", text[a:b], re.IGNORECASE):
                read.used.append((a + m.start(1), a + m.end(1)))  # "on Telegram or Viber"
                first = min(st for st, en in read.used[apps_from:] if en == a)
                if m := re.search(r"(?i)\beither\s+(?:the\s+)?$", text[:first]):
                    read.used.append(m.span())
        if "message" in read.tests and not told_or_typed.names_a_message(text):
            # "on a call, REYES told DIAZ (quote)": whether a call may hold the words is asked
            # after this (`told_or_typed`)
            for m in _ON_A_CALL_RE.finditer(text):
                read.asides.append(m.group(0))
                read.used.append(m.span())
        counts = {p.params.get("expected_count") for p in rows} - {None}
        if (entries := sum(p.template_id == "contact_entry" for p in rows)) > 1:
            counts.add(entries)  # "lists two numbers, ... and ..."
        for m in re.finditer(r"(?<![\w.,:/])[\w-]+", text):
            if (got := self._count_mentions(f"exactly {m.group(0)}")) and got[0] in counts:
                read.used.append(m.span())
        if "count" in read.tests:
            read.used += self._bounds_read(text, counts)
        self._read_quotes(claim, rows, proposals, apps, read)
        return read

    def _bounds_read(self, text: str, counts: set[int | None]) -> Iterator[tuple[int, int]]:
        """Where the text writes the bound of a number the count row holds: "no more than" of "no
        more than five calls", "or fewer" of "five or fewer". Not "no calls more than five minutes
        long", nor a bound on a length."""
        for m in re.finditer(rf"(?i)(?<![\w.,:/])(?:\d+|{_NUMBER_WORD})(?![\w-])", text):
            got = self._count_mentions(f"exactly {m.group(0)}")
            if not got or got[0] not in counts or _UNIT_AFTER_RE.match(text, m.end()):
                continue
            for rx in (_AT_LEAST_RE, _AT_MOST_RE):
                yield from (
                    b.span()
                    for b in rx.finditer(text)
                    if re.fullmatch(r"(?i)\s+(?:a\s+total\s+of\s+)?", text[b.end() : m.start()])
                )
            for rx in (_OR_MORE_RE, _OR_FEWER_RE):
                if b := rx.match(text[m.end() :]):
                    yield m.end(), m.end() + b.end()

    def _read_row(self, text: str, p: Proposal, read: whole_claim.Read) -> None:
        """Adds what kinds of thing one row tests, and the date and time words its range holds."""
        q, tests = p.params, read.tests
        channels = {str(c).strip().casefold() for c in q.get("channels") or ()}
        if p.template_id == "caller" or (
            p.template_id == "record_time" and not q.get("quoted_text")
        ):
            tests.add("call")
        elif CALL_CHANNEL in channels:
            tests |= {"call", "message"} if channels - {CALL_CHANNEL} else {"call"}
        else:
            tests.add("message")
        if channels - {CALL_CHANNEL}:
            tests.add("app")
        if p.template_id in ("sender", "caller") or q.get("sent_by") or q.get("called_by"):
            tests.add("direction")
        if p.template_id in ("sender", "message_count", "contact_entry", "no_contact"):
            tests.add({"message_count": "count", "contact_entry": "contact",
                       "no_contact": "absence"}.get(p.template_id, "sender"))  # fmt: skip
        if p.template_id == "no_contact" and not channels:
            tests |= {"call", "message"}
        if sum(len(q.get(f) or ()) for f in (*PARTY_FIELDS, "device_ids")) > 1:
            tests.add("two")
        if d := q.get("duration_s"):
            tests.add("answered" if tuple(d) == ANSWERED_S else "length")
        if (w := q.get("window")) is not None:
            if p.template_id == "weekday_date":
                # the day the message's own words mean: "sunday 9pm", for Sunday, March 22, 2026
                shown = _FOR_A_DAY_RE.search(text)
                if shown is None:
                    return
                text = " " * shown.start(1) + text[shown.start(1) :]
            first = (
                whole_claim.FIRST_CONTACT_RE.search(text) if p.template_id == "no_contact" else None
            )
            held = self._range_held(text, p, w)
            if first and held.used:
                read.used.append(first.span())
            read.used += held.used
            read.guessed += [text[a:b].strip() for a, b in held.guessed]
            read.turned += [text[a:b].strip() for a, b in held.unread]
            if p.template_id != "no_contact":
                read.unheld += [text[a:b].strip() for a, b in held.each]

    def _tied_days(self, text: str) -> list[tuple[tuple[int, int], date]]:
        """Where the claim writes a day by a defined event, with that day (`event_windows`)."""
        windows = event_windows(text, self._events()) or []
        found = sorted((s, t) for ev in self._events() for s, t in case_events.spans(ev.name, text))
        out = []
        for (s, t), w in zip(found, windows, strict=False):
            tie = _EVENT_TIE_RE.search(text[:s])
            out.append(((tie.start() if tie else s, t), w.start.date()))
        return out

    def _parties_read(
        self, text: str, rows: list[Proposal], proposals: list[Proposal], apps: set[str]
    ) -> list[tuple[int, int]]:
        """Where the text writes a person, a phone, an account or a number the rows hold."""

        def held(field: str) -> set[str]:
            return {str(x) for p in rows for x in p.params.get(field) or ()}

        persons, accounts, devices = held("person_ids"), held("account_ids"), held("device_ids")
        written = {_nfc(h).strip().casefold() for h in held("handles")}
        for people in self._binders(proposals).values():
            persons |= set(people)
        spans: list[tuple[int, int]] = []
        try:
            spans += [
                sp
                for pid, theirs in self._person_spans(text).items()
                if pid in persons
                for sp in theirs
            ]
        except Reject:
            pass
        known = self.data.accounts
        owned = {  # phone -> its confirmed user
            d: person for _, d, person, status in self.data.stipulations if status == "confirmed"
        }
        mine = {known[i].key for i in accounts if i in known}
        phones = devices | {
            a.device_id for a in known.values() if a.key in mine and a.device_id is not None
        }
        spans += [
            (st, en)
            for did, st, en in self._phone_spans(text)
            if did in phones or owned.get(did) in persons
        ]
        # each person's accounts on the apps the rows search, or those a row names one by one:
        # "REYES, using (646) 555-0177" is
        # read only when that number is on all of them, or a message from REYES's other number
        # would pass
        theirs: dict[str, set[str]] = {}
        for _, i, person in self.data.links:
            if person in persons and i in known:
                theirs.setdefault(person, set()).update(
                    a.id for a in known.values() if a.key == known[i].key
                )
        for a in known.values():
            if a.device_id is not None and owned.get(a.device_id) in persons:
                theirs.setdefault(owned[a.device_id], set()).add(a.id)
        alone = {a.id for a in known.values() if a.key in mine or a.device_id in devices}
        # a row on "imessage" searches the app that holds iMessages (iOS "Native Messages")
        on = apps | {
            c.strip().casefold() for c in self.channels() if self._stored_services(c) & apps
        }
        for person in theirs.keys() - held("person_ids"):
            theirs[person] &= alone

        def reads(holders: set[str]) -> bool:
            of = [ids for ids in theirs.values() if ids & holders]
            for ids in of:
                searched = {i for i in ids if not apps or known[i].app.strip().casefold() in on}
                if not searched or not (searched <= holders or self._as_well(rows, holders & ids)):
                    return False
            return bool(of) or bool(holders & alone)

        def places(words: str) -> list[tuple[int, int]]:
            return [
                m.span()
                for m in re.finditer(rf"(?<!\w){re.escape(words)}(?!\w)", text, re.IGNORECASE)
            ]

        low = text.casefold()
        names: dict[str, set[str]] = {}
        for a in known.values():
            for x in (a.identifier, a.display_name):
                if x and len(n := _nfc(x).strip().casefold()) > 1 and n in low:
                    names.setdefault(n, set()).add(a.id)
        for n, holders in names.items():
            if n in written or reads(holders):
                spans += places(n)
        for n in written - names.keys():
            spans += places(n)
        # "DIAZ ((212) 555-2220)": the outer brackets are the sentence's
        for m in _PHONE_RE.finditer(text.replace("((", " (").replace("))", ") ")):
            digits = m.group(0).strip(" .,-")
            if digits.count(")") > digits.count("("):
                digits = digits[:-1]
            n = phone_digits(digits)
            if n is None:
                continue
            holders = {a.id for a in known.values() if _same_number(n, a)}
            if reads(holders) or not holders and any(phone_digits(h) == n for h in written):
                spans.append(m.span())
        return spans + [
            (st, en)
            for ident, st, en in self._numbers_named(text)
            if reads(
                {
                    a.id
                    for a in known.values()
                    if account_names.holds(ident, a.identifier or "", a.app or "")
                }
            )
        ]

    def _as_well(self, rows: list[Proposal], holders: set[str]) -> bool:
        """Whether the rows that search a person come out the same on one account of theirs
        alone: "REYES sent (quote) from (212) 555-0199", where REYES has a Telegram account too."""
        people = {
            person
            for _, i, person in self.data.links
            if i in self.data.accounts
            and any(self.data.accounts[i].key == self.data.accounts[h].key for h in holders)
        }
        mine = [p for p in rows if people & {str(x) for x in p.params.get("person_ids") or ()}]
        if not mine or len(people) != 1 or any(p.params.get("sent_by") for p in mine):
            return False
        claim_id = "one-account"
        same = []
        for h in sorted(holders):
            ends = set()
            for p in mine:
                other = replace(
                    p,
                    params={
                        **p.params,
                        "person_ids": [x for x in p.params["person_ids"] if str(x) not in people],
                        "account_ids": [*(p.params.get("account_ids") or ()), h],
                    },
                )
                ends.add((self._rows_outcome(claim_id, p), self._rows_outcome(claim_id, other)))
            same.append(all(a is not None and a is b for a, b in ends))
            failed = any(a is CheckOutcome.FAIL for a, _ in ends)
            if same[-1] and not failed:
                return True
            if not same[-1] and failed:
                return False
        return bool(same) and all(same)

    def _phones_used(
        self, text: str, rows: list[Proposal], proposals: list[Proposal], read: whole_claim.Read
    ) -> None:
        """A phone the claim says a message was sent from, or that the parties used, when it is
        not theirs. A row that names a phone searches the records found on it, whoever wrote
        them: "REYES, using Item 1, wrote (quote)" is not shown by a message REYES sent to Item 1.
        So such a phone turns the claim. One a message was only found on ("on Item 1, REYES
        wrote") does so where a check fails: another person may have written it there."""
        known, stips = self.data.accounts, self.data.stipulations
        by_row = self._binders(proposals)
        wrote = [
            i
            for i, p in enumerate(proposals)
            if any(p is r for r in rows)
            and (
                p.template_id in ("sender", "caller")
                or p.params.get("sent_by")
                or p.params.get("called_by")
            )
        ]
        counting = {"count", "absence"} & read.tests
        some = wrote or [i for i, p in enumerate(proposals) if any(p is r for r in rows)]
        people = {pid for i in some for pid in by_row.get(i, {})}
        named = {str(a) for i in some for a in proposals[i].params.get("account_ids") or ()}
        their_phones = {d for _, d, person, st in stips if st == "confirmed" and person in people}
        theirs = named | {i for _, i, person in self.data.links if person in people}
        keys = {known[a].key for a in theirs if a in known}
        their_phones |= {a.device_id for a in known.values() if a.key in keys and a.device_id}
        searched = {str(d) for p in rows for d in p.params.get("device_ids") or ()}
        accounts = {str(a) for p in rows for a in p.params.get("account_ids") or ()}
        searched |= {known[a].device_id for a in accounts if a in known}
        for did, st, en in self._phone_spans(text):
            words = text[st:en].strip()
            lead = _USED_LEAD_RE.search(text[:st])
            if counting and did not in searched and lead:
                read.turned.append(words)  # its records are not the only ones searched
            elif lead and did not in their_phones:
                found_on = lead["w"].casefold() in ("on", "in")
                (read.on_fail if found_on or not people | named else read.turned).append(words)
        if wrote and not counting:
            try:
                spans = self._person_spans(text)
            except Reject:
                return
            for pid, theirs in spans.items():
                for st, en in theirs:
                    if pid in people or not _THEIR_PHONE_RE.match(text, en):
                        continue
                    if lead := _USED_LEAD_RE.search(text[:st]):
                        found_on = lead["w"].casefold() in ("on", "in")
                        (read.on_fail if found_on else read.turned).append(text[st:en].strip())

    def _read_quotes(
        self,
        claim: Claim,
        rows: list[Proposal],
        proposals: list[Proposal],
        apps: set[str],
        read: whole_claim.Read,
    ) -> None:
        """Adds the quoted words of the claim no row reads: a message no row searches for, or the
        name of a party no row holds ('sent (quote) to "Lou"')."""

        def key(x: str) -> str:
            return re.sub(r"[\W_]+", "", _nfc(x).casefold())

        flat = _flat(_nfc(claim.text))
        names = {key(n) for n in self._names(claim.text)}
        searched = {key(str(q)) for p in proposals if isinstance(p.params, Mapping)
                    and (q := p.params.get("quoted_text"))}  # fmt: skip
        counting = {"count", "absence"} & read.tests
        for m in _QUOTE_SPAN_RE.finditer(flat):
            words = m.group(0)[1:-1].strip()
            if not key(words):
                continue
            if key(words) in names:
                read.names.append(m.span())
            if whole_claim.ALIAS_RE.search(flat[: m.start()]):
                read.asides.append(words)
            elif key(words) in names and _quote_is_a_party(flat, *m.span()):
                name = words.rstrip(" ,.")
                if self._parties_read(name, rows, proposals, apps):
                    continue
                (read.turned if counting else read.unheld).append(words)
            elif counting:
                read.turned.append(words)  # a count of messages reads no words
            elif not any(key(words) in q for q in searched):
                # '(quote) and "the courier is late"': one more message, said of the same people
                other = _QUOTE_JOIN_RE.search(flat[: m.start()])
                (read.asides if other else read.unread).append(words)

    def maybe_spoken(self, claim: Claim, proposals: list[Proposal]) -> told_or_typed.Spoken | None:
        """Why the words may have been said on a call, so no typed message settles the claim
        (`told_or_typed`), or None."""
        text = _unquoted(_nfc(claim.text))
        try:
            named = [sp for spans in self._person_spans(text).values() for sp in spans]
        except Reject:
            named = []
        for start, end in [*named, *((st, en) for _, st, en in self._phone_spans(text))]:
            # "told Signal Mike": a name does not say the words were typed
            text = text[:start] + "X" * (end - start) + text[end:]
        return told_or_typed.maybe_spoken(claim.id, text, proposals, self.data, self.conn)

    def gap(self, claim: Claim, proposals: list[Proposal]) -> str | None:
        """What the kept proposals leave untested (`coverage_gap`), or a person the claim
        names outside quoted words whom no core proposal binds (`unbound_person`)."""
        return (
            coverage_gap(
                claim, proposals, frozenset(self._names(claim.text)), tuple(self._events())
            )
            or self.unbound_person(claim, proposals)
            or self._unbound_contact(claim, proposals)
        )

    def _unbound_contact(self, claim: Claim, proposals: list[Proposal]) -> str | None:
        """A saved contact the claim names that no row with a time range or a length searches:
        "The message (quote) from REYES to DIAZ was sent to Kay on June 2" tested on REYES and
        DIAZ alone took that day for their message's."""
        rows = [
            p
            for p in proposals
            if p.is_core
            and isinstance(p.params, Mapping)
            and _tested(p.template_id)
            and (p.params.get("window") or p.params.get("duration_s"))
        ]
        if not rows:
            return None
        for name in self._names_unknown(claim.text)[1]:
            if not any(self._row_names(p, name) for p in rows):
                return f"the claim names {name!r} but no assumption tests a record with them"
        return None

    def unbound_person(self, claim: Claim, proposals: list[Proposal]) -> str | None:
        """For a claim whose checks alone can make it SUPPORTED (communication, timing and
        count, rules 0.5.0 "checked"), a person the claim names outside quoted words whom no
        core proposal binds, as a gap; None when every one is bound.

        A person is bound when a core proposal names them (person_ids), or names an account
        (by its id, or a handle that is its identifier or display name) an expert's confirmed
        identity link ties to them, or one of a phone's own accounts whose owner an expert
        confirmed (a device_owner stipulation). The one written to is asked for too, since a
        sender row tests the writer alone: a person by name, and a number or a handle through
        a core time or count row naming both sides (Arsh, 2026-11-10: a checked SUPPORTED
        proves who received the message). A person named only inside a kept time range's
        words is not asked for. Otherwise "SUBJECT-1
        texted the COURIER from the BURNER: ..." is judged on the BURNER having sent the
        words, with SUBJECT-1's use of the BURNER untested (case05 C04, a false SUPPORTED)."""
        if claim.claim_type not in _CHECKED_TYPES:
            return None
        try:
            named = self._named_people(claim, proposals)
        except Reject as e:
            return str(e)
        bound = {pid for people in self._binders(proposals).values() for pid in people}
        stated = self._stated_spans(claim, proposals)
        loose = sorted(named - bound)
        if loose:
            names = person_names(self.conn)
            who = ", ".join(names[pid][0] if pid in names else pid for pid in loose)
            return f"the claim names {who} but no assumption ties them to the records it tests"
        if why := self._account_not_the_writers(claim, proposals):
            return why
        # Whom the message went to, written as a number or a handle ("PETROV wrote to
        # @northstar"): a sender row tests the writer only, so some core time or count row must
        # hold both sides (its check asks every record to involve each side, involves_all).
        # The row must name that very recipient: a time row between PETROV and @northstar
        # does not test "PETROV wrote to @other" (Greptile on #257).
        if _QUOTED_MESSAGE.search(claim.text):
            two_sided = [
                p for p in proposals if p.is_core and p.template_id in _TWO_SIDED and _sides(p) >= 2
            ]
            for words in self._written_recipients(_unquoted(_nfc(claim.text)), stated):
                if not any(self._row_names(p, words) for p in two_sided):
                    return (
                        f"the claim names {words.strip()!r} as whom the message went to but no"
                        " assumption tests it"
                    )
        return None

    @staticmethod
    def _stated_spans(claim: Claim, proposals: list[Proposal]) -> list[tuple[int, int]]:
        """Where the claim's flattened, case-folded text holds a kept time range's own words.
        A person named inside them is when, not who: in "At 10:05 p.m. ... REYES received a
        phone call ..., and after that call PETROV sent ..." the range tests PETROV's message,
        and the call only dates it."""
        low = _flat(_nfc(claim.text)).casefold()
        stated: list[tuple[int, int]] = []
        for p in proposals:
            w = p.params.get("window") if isinstance(p.params, Mapping) else None
            raw = _flat(_nfc(w.raw)).casefold() if w is not None and w.raw else ""
            at = low.find(raw) if raw else -1
            while at >= 0:
                stated.append((at, at + len(raw)))
                at = low.find(raw, at + 1)
        return stated

    def _named_people(self, claim: Claim, proposals: list[Proposal]) -> set[str]:
        """The people a claim names outside quoted words that unbound_person asks to be bound:
        not one named only inside a kept time range's own words, unless the writer. Raises
        Reject when the names cannot be read."""
        spans = self._person_spans(_unquoted(_nfc(claim.text)))
        # The quoted message's writer is never only a time: a range that swallows "SUBJECT-1
        # texted" does not free SUBJECT-1.
        quote = self.the_quote(claim, proposals) if _QUOTED_MESSAGE.search(claim.text) else None
        writer = self.stated_sender(claim, quote) if quote else None
        stated = self._stated_spans(claim, proposals)
        return {
            pid
            for pid, found in spans.items()
            if found
            and not all(
                pid != writer and any(a <= s and e <= b for a, b in stated) for s, e in found
            )
        }

    def _binders(
        self, proposals: list[Proposal]
    ) -> dict[int, dict[str, tuple[set[str], set[str]]]]:
        """For each core proposal (by index), the people it binds and how: each person maps to
        the account ids and handles that tie them, both empty when person_ids name them. A
        person is tied by an expert's confirmed identity link or device_owner stipulation on
        an account the proposal names (by id, or a handle that is the account's identifier or
        display name)."""
        data = self.data
        # By account key (app and identifier), as the checks read a party (person_party): a
        # confirmed link or owner on one phone's copy of an account binds every copy of it.
        owners: dict[str, set[str]] = {}
        for _, device, person, status in data.stipulations:
            if status == "confirmed":
                owners.setdefault(device, set()).add(person)
        by_key: dict[object, set[str]] = {}
        for _, account_id, person in data.links:
            if (acc := data.accounts.get(account_id)) is not None:
                by_key.setdefault(acc.key, set()).add(person)
        for acc in data.accounts.values():
            if acc.device_id is not None and acc.device_id in owners:
                by_key.setdefault(acc.key, set()).update(owners[acc.device_id])
        out: dict[int, dict[str, tuple[set[str], set[str]]]] = {}
        for i, p in enumerate(proposals):
            if not p.is_core:
                continue
            params = p.params if isinstance(p.params, Mapping) else p.params.model_dump()
            mine = out.setdefault(i, {})
            for pid in params.get("person_ids") or []:
                mine[pid] = (set(), set())
            given = list(params.get("handles") or [])
            handles = {_nfc(h).strip().casefold(): h for h in given}
            for acc in data.accounts.values():
                names = (acc.identifier, acc.display_name)
                written = {_nfc(x).strip().casefold() for x in names if x}
                by_id = acc.id in (params.get("account_ids") or [])
                hit = written & handles.keys()
                if not (by_id or hit):
                    continue
                for pid in by_key.get(acc.key, set()):
                    ids, hs = mine.setdefault(pid, (set(), set()))
                    if pid in (params.get("person_ids") or []):
                        continue  # named outright
                    if by_id:
                        ids.add(acc.id)
                    hs.update(handles[h] for h in hit)
        return out

    def _tie_account_people(self, claim: Claim, out: list[Proposal]) -> list[Proposal]:
        """Filler 21 (Claude review on #288; Arsh 2026-12-09: "Merge as signed, fix gap
        later"). Rules 3d' and 3d'' (0.6.0, 0.7.0) let an open "complicates" on a checked core
        time through when a core identity row exists, whoever it ties (3d'), or when no core
        assumption names a person in person_ids (3d''). A person the claim names whom only an
        account ties to its rows is in no person_ids, so such a claim read as naming no
        person. For a communication, timing or count claim with a core time row and checks on
        every core row, each such person, unless a core row names them in person_ids or a core
        identity row ties them, gets a core person_identity row ("the account belongs to
        PETROV") that no check reads: the claim keeps its checks, so a failed one still
        contradicts, but a SUPPORTED needs the expert to accept that row. Nothing is added
        when a core row names someone in person_ids and no core row is an identity row, since
        neither rule can free the label then."""
        if claim.claim_type not in _CHECKED_TYPES:
            return out
        core = [(i, p, TEMPLATES.get(p.template_id)) for i, p in enumerate(out) if p.is_core]
        if not core or any(t is None or not t.checks for _, _, t in core):
            return out
        if not any(t.kind is AssumptionKind.TIME for _, _, t in core if t is not None):
            return out
        try:
            named = self._named_people(claim, out)
        except Reject:
            return out  # unbound_person reports it
        binders = self._binders(out)
        by_name: set[str] = set()
        by_identity: set[str] = set()
        ties: dict[str, tuple[set[str], set[str]]] = {}
        for i, _, t in core:
            for pid, (ids, hs) in binders.get(i, {}).items():
                if not ids and not hs:
                    by_name.add(pid)
                if t is not None and t.kind is AssumptionKind.IDENTITY:
                    by_identity.add(pid)
                acc_ids, handles = ties.setdefault(pid, (set(), set()))
                acc_ids |= ids
                handles |= hs
        identity = any(t is not None and t.kind is AssumptionKind.IDENTITY for _, _, t in core)
        if by_name and not identity:
            # a core row names a person in person_ids and none is an identity row: neither
            # 3d'' (a person is named) nor 3d' (no identity row) can free the label
            return out
        added = list(out)
        for pid in sorted(named - by_identity - by_name):
            if pid not in ties:
                continue  # not bound at all: unbound_person reports it
            acc_ids, handles = ties[pid]
            params: dict[str, Any] = {"person_ids": [pid]}
            if acc_ids:
                params["account_ids"] = sorted(acc_ids)
            if handles:
                params["handles"] = sorted(handles)
            added.append(Proposal("person_identity", params, is_core=True, code_made=True))
        return added

    def unread_words(
        self,
        text: str,
        raws: Iterable[str] = (),
        tests: Iterable[str] = (),
        counts: int = 1,
        expected: Collection[int] | None = None,
        devices: Collection[str] | None = None,
        tested_lengths: Collection[tuple[int, int]] = (),
        read_zones: Collection[str] = (),
        read_quotes: Collection[str] | None = None,
    ) -> list[str]:
        """The words of a claim, outside quoted words, that no check reads (`plain_tokens`):
        what is left once code blanks the persons, phones, numbers, handles, account names and
        apps it reads, every date and time code reads, and the time ranges `raws` (a kept
        proposal's words) that hold nothing more. `tests` names what the kept rows test
        ("call", "count", "length", "contact", "each_way"; `_GATED_WORDS`), `counts` how many
        distinct kept rows count, and `expected` (when given) the numbers they count. A second
        act ("and @northstar wrote to PETROV"), a time of day outside every kept range, more
        numbers than counting rows, or a number no counting row counts, is a part no row tests.
        With `devices` (the phones the kept rows search), a phone the claim writes that no row
        searches is a part no row tests: "on Item 2, PETROV wrote ..." passed on a message on
        Item 1 (Claude review on #265). `tested_lengths` are the lengths the kept rows test, as
        `duration_range` reads them: a length that could be an ordinal ("a second") is read
        only as part of one of them (Claude review on #279).
        Empty when the claim states only what its checks test."""
        tests = frozenset(tests)
        flat = _flat(_nfc(text))
        replies: list[re.Match[str]] = []  # a quoted reply's words are plain, yet still an act
        for rx in (_READ_QUOTE_RE, _ALL_RECORDED_RE, _RECORDS_SAY_RE, _REPLY_QUOTED_RE):
            if rx is _REPLY_QUOTED_RE:
                said = _unquoted(flat)
                # a handle or an address is an account, not an act: "to @replied" (CodeRabbit
                # on #265)
                owned = [x.span() for r in (_HANDLE_RE, _WEB_ADDRESS_RE) for x in r.finditer(said)]
                replies = [
                    m
                    for m in rx.finditer(flat)
                    if _ACT_VERB_RE.fullmatch(m.group(0))
                    and said[m.start() : m.end()] == m.group(0)
                    and not any(a <= m.start() and m.end() <= b for a, b in owned)
                ]
            if rx is _REPLY_QUOTED_RE:
                # "a call back to "Marc Garage"": the quote is a party's name, not the reply's
                # words, so "back" stays a word no check reads (Claude review on #279)
                # A quoted message after the party ('replied to "DFIR Two" on LINE, "Lol."')
                # is still the reply's words.
                # A call "back" ("called back "X"", "a call back to the party displayed as
                # "X"") is never a reply's quoted words. Parties are read on the text before
                # "displayed as" was blanked (same length).
                kept, outside, whole = flat, _unquoted(flat), _flat(_nfc(text))
                for m in rx.finditer(kept):
                    if m.group(0).casefold() == "back" and _CALL_BEFORE_BACK_RE.search(
                        kept, 0, m.start()
                    ):
                        continue
                    end = _SENTENCE_END_RE.search(outside, m.end())
                    quotes = _QUOTE_SPAN_RE.finditer(
                        whole, m.end(), end.start() if end else len(whole)
                    )
                    if not all(_quote_is_a_party(whole, q.start(), q.end()) for q in quotes):
                        flat = flat[: m.start()] + " " * (m.end() - m.start()) + flat[m.end() :]
                continue
            flat = rx.sub(lambda m: " " * len(m.group(0)), flat)
        # every apostrophe-like mark after a word ("ORLOV‘s", "DIAZ´s", "REYES` call") reads as
        # an apostrophe, once, before anything reads the claim (Claude duet on d5c08af, #312)
        # the text `_unquoted` pairs quotes on: a word blanked above can open a quote glued to
        # it ("reading'ORLOV called DIAZ'"), which the claim's own text does not pair (Claude
        # duet on 5db49b6)
        paired = re.sub(r"\s", " ", flat)
        quote_blanked = [
            i for i, (x, y) in enumerate(zip(flat, _unquoted(flat), strict=True)) if x != y
        ]
        bare = _apostrophes(_unquoted(flat))
        cut: list[tuple[int, int]] = []
        ranges: list[tuple[int, int]] = []  # every kept range's words, blanked or not
        for raw in raws:
            r = _flat(_nfc(raw)).strip()
            # searched in the claim's own text, so a span is never off by a letter that
            # casefolds longer ("ß"; Claude review on #265)
            found = [m.span() for m in re.finditer(re.escape(r), bare, re.IGNORECASE)] if r else []
            ranges += found
            # A kept range's words are blanked only when they hold nothing past the dates and
            # times code reads: a model may keep "On March 12, 2026, while driving" as a day's
            # range, and "while driving" must still be read (Greptile on #265).
            if not self.unread_words(
                raw,
                tests=tests,
                counts=counts,
                expected=expected,
                devices=devices,
                tested_lengths=tested_lengths,
                read_quotes=read_quotes,
            ):
                cut += found
        extra: list[str] = []
        # "the contact displayed as", "the number shown as": a saved contact, or a phone number,
        # that no check reads; read before "displayed as" (plain naming) is blanked (Claude
        # review on #279)
        # Read on every path, beside a contact_entry row too: a row names one saved contact,
        # and the words may name another (CodeRabbit on #279).
        whole = _flat(_nfc(text))  # `flat` has "displayed as" blanked by now
        for shown in _CONTACT_SHOWN_RE.finditer(_unquoted(whole)):
            extra.append(" ".join(shown.group(0).casefold().split()))
        unquoted_whole = _unquoted(whole)
        # where the claim writes a person or a phone the checks read: "the phone number for
        # REYES" names REYES, not a saved contact (Claude review on #282)
        try:
            persons_at = [
                sp for spans in self._person_spans(unquoted_whole).values() for sp in spans
            ]
        except Reject:
            persons_at = []  # a name in lower case: read below, where its words stay unread
        read_at = [*persons_at, *((st, en) for _, st, en in self._phone_spans(unquoted_whole))]
        # an app's words before the noun ("the WhatsApp number") name the channel, not a side,
        # and so do the plain words in capitals ("THE PHONE NUMBER FOR REYES", "AN UNKNOWN
        # NUMBER CALLED PETROV")
        app_words = {
            *_PLAIN_BEFORE_NOUN,
            *(
                w
                for a in (
                    *(c.casefold() for c in self.channels()),
                    *(a.casefold() for words in APP_ALIASES.values() for a in words),
                    *APP_ALIASES,
                )
                for w in a.split()
            ),
        }

        def unread_name(st: int, en: int, at: Collection[tuple[int, int]]) -> bool:
            """Whether the words at [st, en) hold none of the spans `at` the checks read."""
            return not any(a <= st < b or st <= a < en for a, b in at)

        def read_whole(st: int, at: Collection[tuple[int, int]]) -> bool:
            """Whether the name at `st` is wholly one the checks read: "the number REYES" is,
            "the number REYES Garage" is not (CodeRabbit on #282)."""
            for a, b in at:
                if a <= st < b:
                    on = _NAME_GOES_ON_RE.match(whole, b)
                    if (
                        on is None
                        or (w := on.group(1).rstrip(".").casefold()) in app_words
                        or (w in _NAME_STOP_WORDS)
                    ):
                        return True
            return False

        for named in _SIDE_NAMED_RE.finditer(unquoted_whole):
            # "the contact Marc Garage": an article or possessive before the noun and a name
            # after it; a bare "Contact" only before a quote, "named" or a capitalised name
            # (Claude review on #279; filler 15)
            how = named.group("how")
            # 'the contact saved as "Bob"' and 'the number saved as "Bob"' stay unread beside a
            # contact entry row too: a row names one saved contact, and the words may name
            # another (CodeRabbit on #279 and #282)
            number = named.group("noun").casefold().startswith("number")
            verb = False
            if (
                number
                and how
                and how.casefold() == "called"
                and not _OPEN_QUOTE_RE.match(whole, named.end())
                and not _NUMBER_CALLED_NAMED_RE.search(whole, 0, named.start())
                and (sp := re.match(r"\s+", whole[named.end() :])) is not None
                and (
                    _PRONOUN_RE.match(whole, at := named.end() + sp.end())
                    # "a number called +1 (212) ...", a whole phone, never "2Fast" (CodeRabbit)
                    or (
                        (phone := _PHONE_RE.match(whole, at)) is not None
                        and phone_digits(phone.group(0).strip(" .,-")) is not None
                    )
                    or read_whole(at, read_at)
                )
            ):
                # "a number called PETROV" (a person or a phone the checks read, or "him") is
                # the call's verb, never a name (Claude review on #282); "between him and the
                # number called Marc Garage", 'the number called "Marc Garage"' and "called
                # the number called Marc Garage" name it (CodeRabbit, Claude review on #282).
                # A saved contact stays unread either way: "his contact called PETROV" names
                # the caller as one, and "spoke to his contact called Marc Garage" names the
                # side (Claude review on #282)
                how, end, verb = None, named.end("noun"), True
            else:
                end = named.end()
            after = whole, end
            if named.group("art") and any(
                # "the Marc Garage number": a capitalised name before the noun that is no
                # app's and no read person's (Claude review on #282)
                w.group(0).casefold() not in app_words
                and unread_name(off + w.start(), off + w.end(), persons_at)
                for off in [named.end("art")]
                for w in re.finditer(r"(?-i:[A-Z])[\w-]*", whole[off : named.start("noun")])
            ):
                by_name = True  # "The Marc Garage number called PETROV" too (Claude review)
            elif verb:
                by_name = False  # "AN UNKNOWN NUMBER CALLED PETROV" (Claude review on #282)
            elif number and named.group("art"):
                by_name = (m := _NUMBER_NAME_AFTER_RE.match(*after)) is not None and not (
                    read_whole(m.end() - 1, read_at)
                )
            elif named.group("art"):
                # "his WhatsApp contact REYES" names REYES, whom the checks read, as filler 14
                # read it; "the contact REYES" and "his contact, REYES," still name a saved
                # contact, as in filler 14, and so does a phone ("his contact (212) 555-0199")
                # (Claude review on #282)
                # plain words ("the saved contact REYES") still name a saved contact
                words_between = any(
                    w.casefold() not in _PLAIN_BEFORE_NOUN
                    for w in whole[named.end("art") : named.start("noun")].split()
                )
                by_name = (m := _NAME_AFTER_RE.match(*after)) is not None and (
                    not words_between or not read_whole(m.end() - 1, persons_at)
                )
            else:
                by_name = _CAP_AFTER_RE.match(*after) and _CALL_BEFORE_CONTACT_RE.search(
                    whole, 0, named.start()
                )
            if how or _OPEN_QUOTE_RE.match(*after) or by_name:
                # from the unquoted words: the drop reason never copies a quote (Claude review)
                extra.append(" ".join(unquoted_whole[named.start() : end].casefold().split()))
        # Searched on the text with its quotes, which '"Marc Garage", his contact' needs, but
        # never read inside a quoted message ('wrote "Alex (a contact) will call."'): the
        # bracket, comma or word that sets it apart must stand outside every quote
        # (CodeRabbit on #279)
        for m in (
            *(m for rx in _SIDE_AFTER_RES for m in rx.finditer(whole)),
            *(
                m
                for q in _QUOTE_SPAN_RE.finditer(whole)
                if (
                    _quote_is_a_party(whole, q.start(), q.end())
                    or _CALL_BEFORE_QUOTE_RE.search(whole, 0, q.start())
                )
                and (m := _SIDE_LATER_RE.match(whole, q.end())) is not None
            ),
        ):
            sep = m.group("sep")
            at = m.start("sep") + len(sep) - len(sep.lstrip())
            # a noun an earlier form already named ("his phone number") is listed once (Claude
            # review on #282)
            noun = m.group("noun").casefold()
            if not unquoted_whole[at].isspace() and not any(noun in e.split() for e in extra):
                extra.append(noun)
        # "from March 10, 2026, through March 14, 2026": the word that joins the two ends of a
        # range a row tests whole says nothing more (find W30)
        cut += [
            m.span("join")
            for m in _DAYS_THROUGH_RE.finditer(bare)
            if not ranges or any(a <= m.start("first") and m.end() <= b for a, b in ranges)
        ]
        # "at 9 p.m. and at 10 p.m.": a time of day outside every kept range is one no row
        # tests (Claude review on #265); with no range at all, `coverage_gap` asks for one
        if ranges and any(
            not any(a <= m.start() and m.end() <= b for a, b in ranges)
            for rx in (_TIME_RE, _TIME24_RE, _CLOCK_WORD_RE)
            for m in rx.finditer(bare)
        ):
            extra.append("a second time")
        # "On March 12, 2026 and on March 13, 2026": a date no kept range's words reach is a
        # day no row tests (CodeRabbit on #265)
        if ranges and any(
            not any(a < m.end() and m.start() < b for a, b in ranges)
            for rx in (_DATE_RE, _NUM_DATE_RE)
            for m in rx.finditer(bare)
        ):
            extra.append("a second date")
        # "sent texts": more than one message, plain only beside a count, so a plural is never
        # blanked as an app's alias, an account's name ("Texts") or a person's alias ("TEXTS")
        # (CodeRabbit on #265)
        plural = set() if "count" in tests else {"texts", "text messages", "imessages", "messages"}
        parties: list[tuple[int, int]] = []  # where the claim writes a person or an account
        try:
            parties += [sp for spans in self._person_spans(bare).values() for sp in spans]
        except Reject:
            pass  # a name in lower case: its words stay, and read as words no check reads
        cut += [sp for sp in parties if " ".join(bare[slice(*sp)].casefold().split()) not in plural]
        parties += [m.span() for m in _HANDLE_RE.finditer(bare)]
        phones: list[tuple[int, int]] = []
        for did, st, en in self._phone_spans(bare):
            phones.append((st, en))
            if devices is None or did in devices:
                cut.append((st, en))
            elif "a phone no row searches" not in extra:
                extra.append("a phone no row searches")
        named_numbers = [(st, en) for _, st, en in self._numbers_named(bare)]
        cut += named_numbers
        for rx in (_ADDRESS_RE, _HANDLE_RE, _DATE_RE, _NUM_DATE_RE, _TIME_RE, _TIME24_RE,
                   _YEAR_RE):  # fmt: skip
            cut += [m.span() for m in rx.finditer(bare)]
        # only a phone number: "one of 10000 messages" is a count (CodeRabbit on #265)
        phone_numbers = [
            m.span()
            for m in _PHONE_RE.finditer(bare)
            if phone_digits(m.group(0).strip(" .,-")) is not None
        ]
        cut += phone_numbers
        # a number is an account too: "PETROV and +1 (212) 555-0122 wrote" names two writers
        # (CodeRabbit on #265); a number's span may end on the space after it
        parties += [
            (a, a + len(bare[a:b].rstrip(" .,-"))) for a, b in named_numbers + phone_numbers
        ]
        if "call" in tests and "direction" not in tests:
            # "had been by ORLOV", "the call of ORLOV with DIAZ", "ORLOV -> DIAZ": who placed
            # the call, said away from the call word, which no row beside a time row reads
            # (Grok review on 3f4f197, #312)
            for w in _call_placed_by(bare, parties + phones):
                if w not in extra:
                    extra.append(w)
            # a side with a word beside it that is not a neutral link may be who placed or got
            # the call (validation overseer probe on 0fa1047, #312)
            for w in _unlinked_side_words(bare, parties, phones):
                if w not in extra:
                    extra.append(w)
            # A side's own call, read on the claim's own words: a kept range is blanked when
            # it holds nothing past what code reads, and a range a model keeps as "9:05 p.m.
            # phone call with DIAZ" must not take the "call" away from "ORLOV's" before it
            # (overseer probe on 5eb8860, #312).
            for m in _CALL_DIRECTION_PHRASE_RE.finditer(bare):
                w = " ".join(m.group(0).casefold().split())
                if w not in extra:
                    extra.append(w)
            if "message" not in tests:
                # read before apps are blanked too: "texted" also names the phone's own
                # messages app (APP_ALIASES)
                for m in _MESSAGE_ACT_RE.finditer(bare):
                    w = m.group(0).casefold()
                    if w not in extra:
                        extra.append(w)
        for m in _TIME_RE.finditer(bare):
            # "between 10 and 11 a.m.": the bare first hour is a time code reads
            if (h := _BARE_HOUR_RE.search(bare[: m.start()])) is not None:
                cut.append((h.start(1), h.end(2) if h.group(2) else h.end(1)))
        lengths: list[str] = []
        length_spans: list[tuple[int, int]] = []  # the lengths a row tests, where written
        if "length" in tests and tested_lengths:
            # a length the claim states is read only where it is the length a row tests: "a
            # second WhatsApp call that lasted two minutes" keeps "a second" (an ordinal), and
            # "a 30 second call that lasted about two minutes" keeps "30 second", words no
            # check reads (CodeRabbit and Claude review on #279)
            spans, untested = _tested_lengths_in(bare, tested_lengths)
            cut += spans
            length_spans = spans
            # "for" right before a tested length ("connected for about two minutes") says how
            # long, not who the call was for (Claude duet on be8aeb3, #312)
            cut += [
                (m.start(), m.end())
                for st, _ in spans
                if (m := _FOR_BEFORE_LENGTH_RE.search(bare[:st])) is not None
            ]
            untested += _judged_leads(bare, spans)
            extra += [w for w in untested if w not in extra]
        elif "length" in tests:
            # no tested length given (direct callers only; the filler always gives them): every
            # spoken length but an ordinal-like one, as before filler 14
            cut += [
                m.span()
                for m in _SPOKEN_LENGTH_RE.finditer(bare)
                if not _SECOND_ORDINAL_FORM_RE.fullmatch(m.group(0).casefold())
            ]
        # "over one hour", "an hour after the call": a length no row tests, whose words are
        # each plain alone; beside a tested length, what is left of it ("one minute and a
        # quarter hour", where the row tests "one minute") (CodeRabbit on #265)
        for m in _UNTESTED_LENGTH_RE.finditer(_blank(bare, cut)):
            w = " ".join(m.group(0).casefold().split())
            if w not in lengths:
                lengths.append(w)
        # a unit no number leads into is no length a row can test (`_BARE_UNIT_RE`)
        blanked = _blank(bare, cut)
        stated = [
            m.span() for rx in (_UNTESTED_LENGTH_RE, _DIGIT_LENGTH_RE) for m in rx.finditer(blanked)
        ]
        for m in _BARE_UNIT_RE.finditer(blanked):
            if not any(a <= m.start() < b for a, b in stated):
                w = " ".join(m.group(0).casefold().split())
                if w not in lengths:
                    lengths.append(w)
        for m in _SPAN_WORD_RE.finditer(blanked):
            w = m.group(0).casefold()
            if w not in extra:
                extra.append(w)
        # what the checks read, found on the claim as written, as `check_window` and `_window`
        # read it; offsets line up with `bare` only where NFC leaves the claim unchanged, and
        # otherwise nothing is freed (safe side)
        same = _nfc(text) == text
        judged = (
            [sp for sp, wrong in _weekday_judgements(_unquoted(_flat(text)), set()) if not wrong]
            if same
            else []
        )
        unread_zone = _weekday_zone_app_words(
            blanked, tests, _zones_read(text, read_zones) if same else [], judged
        )
        for w in unread_zone:
            if w not in extra:
                extra.append(w)
        phrases = _blank(bare, cut)
        # An account's or person's name in the case is read only where the claim writes it as
        # a name, not as a plain lower-case word: an account shown as "Photo" never hides
        # "sent a photo" (Claude review on #265).
        for n in sorted({n for n in self._names(bare) if len(n) > 2}, key=len, reverse=True):
            if " ".join(n.casefold().split()) in plural:
                continue
            for m in re.finditer(rf"(?<!\w){re.escape(n)}(?!\w)", bare, re.IGNORECASE):
                if not re.fullmatch(r"[^\W\d_A-Z]+(?:\s+[^\W\d_A-Z]+)*", m.group(0)):
                    cut.append(m.span())
        # acts are read before apps are blanked: "texted" names the phone's own messages apps
        # and is still an act
        acted = _blank(bare, cut)
        if "call" in tests:  # "spoke with REYES by phone": the call row reads "by phone"
            cut += [m.span(1) for m in _SPOKE_BY_PHONE_RE.finditer(bare) if m.group(1)]
            # the call log's channel "call" is no app's name: "called" and "a call" are read by
        # `_GATED_WORDS` (Claude review on #265)
        apps = {c.casefold() for c in self.channels()} - {CALL_CHANNEL}
        apps |= {a.casefold() for words in APP_ALIASES.values() for a in words}
        apps |= set(APP_ALIASES)
        for n in sorted(apps - plural, key=len, reverse=True):
            # the same matcher as binding: "Line-Business" is Line Business (CodeRabbit on #265)
            cut += [
                sp
                for sp in self._app_mentions(bare, n)
                if " ".join(bare[sp[0] : sp[1]].casefold().split()) not in plural
            ]
        words = _blank(bare, cut)
        # "sent a video": a kind of message no check reads, not an app (CodeRabbit on #265)
        # every blanking here keeps the text's length: `plain_tokens` blanks the phrases it
        # finds in `phrases` at the same offsets in `words` (Claude review on #279)
        words = _OTHER_CALL_APPS_RE.sub(
            lambda m: m.group(0) if m.group(0).casefold() == "video" else " " * len(m.group(0)),
            words,
        )
        words = _OTHER_CALL_APPS_CAP_RE.sub(lambda m: " " * len(m.group(0)), words)
        # acts: each verb, or each set of verbs leading to one quoted message, read on the
        # claim's words with kept ranges, names, numbers and addresses blanked
        acts = set()
        last: dict[int, int] = {}  # a quote's end -> where the last verb leading to it ends
        verbs = sorted([*_ACT_VERB_RE.finditer(acted), *replies], key=lambda m: m.start())
        if "both_ways" not in tests and any(_two_subjects(bare, m.start(), parties) for m in verbs):
            # "PETROV and @northstar wrote": an act for each writer, and a sender row reads
            # one; only a count that sets each way reads both (Claude review on #265)
            extra.append("a second writer")
        for m in verbs:
            q = _LEADS_TO_QUOTE_RE.match(flat, m.end())
            if not q:
                acts.add(("verb", m.start()))
                continue
            # verbs leading to one quote are one act only with one subject: 'PETROV texted
            # REYES and asked: "..."'. A later verb with any subject of its own ("and REYES
            # wrote", ", who replied") is another act (CodeRabbit on #265). With no "and", "but",
            # "or" or comma between them, a bare "then" joins them instead: "texted @northstar
            # then asked" is one act, "texted @northstar then @northstar asked" two.
            if q.end() not in last or not _SAME_SUBJECT_RE.fullmatch(
                _later_clause(bare[last[q.end()] : m.start()])
            ):
                acts.add(("quote", q.end(), m.start()))
            last[q.end()] = m.end()
        if len(acts) > 1:
            extra.append("a second act")
        if "count" in tests:
            stated = self._count_mentions(words)
            # "sent REYES 3 messages and REYES sent PETROV 5": a number no counting row tests
            # (Claude review on #265), or one no counting row counts (CodeRabbit on #265)
            if len(stated) > counts or (
                expected is not None and any(n not in expected for n in stated)
            ):
                extra.append("a second count")
        # a message's own kind, one record: "messages" stays, plain only beside a count
        # (Claude review on #265)
        words = re.sub(
            r"(?i)\b(?:imessage|message|sms|mms|rcs|e-?mail|e-?mailed)\b",
            lambda m: " " * len(m.group(0)),
            words,
        )
        unshaped = quoted = False
        beside_call = "call" in tests and "direction" not in tests
        # Every quoted span is read apart, in every claim, and fails closed
        # (`_quote_left_unread`): a span the rows' quotes do not read in full is a quoted
        # phrase no row reads. Quoted words are blanked before either list reads the claim, so
        # beside call rows 'ORLOV had a call with DIAZ at 11:40 p.m., "his call"' passed on
        # the time row (Claude duet on dc4c5a6); a row reading part of a quote left the rest
        # unread (on 3ef246f); an emoji, "$$$" or an arrow after the words, or a quote of an
        # arrow alone, passed a letters-or-digits test (on 1d93e2b). The spans read are those
        # the claim's own text pairs and those `_unquoted` pairs once words are blanked, so a
        # quote glued to a blanked word ("reading'ORLOV called DIAZ'", "the two'...'",
        # "displayed as'...'") is read too (on 5db49b6). Away from call rows a party's name
        # in quotes is no message (as in the fill step's two-quote rule); beside them every
        # span is read.
        # Read only where the caller names the quotes its rows read (the fill step does), and
        # always beside call rows.
        reading = beside_call or read_quotes is not None
        whole = _flat(_nfc(text))
        read = [q for x in read_quotes or () if (q := " ".join(_nfc(x).casefold().split()))]
        names = set() if beside_call else {_name_key(n) for n in self._names(text)}
        spans = (
            {m.span() for src in (whole, paired) for m in _QUOTE_SPAN_RE.finditer(src)}
            if reading
            else set()
        )
        for a, b in sorted(spans):
            inner = whole[a + 1 : b - 1]
            if (k := _name_key(inner)) and k in names and _quote_is_a_party(whole, a, b):
                continue
            if _quote_left_unread(inner, read):
                quoted = True
        # The guard (overseer ruling on the third return): a character `_unquoted` blanks that
        # lies in no span read above is a quoted phrase no row reads, so the blanking and the
        # read can never part again.
        if reading and any(not any(a <= i < b for a, b in spans) for i in quote_blanked):
            quoted = True
        if beside_call:
            # the whole sentence, read as a shape: one of a closed list, or held
            # (`_DIRECTION_FREE_SHAPES_RE`); named only when no word is
            typed = [
                (*m.span(), "T")
                for rx in (
                    _DATE_RE,
                    _NUM_DATE_RE,
                    _TIME_RE,
                    _TIME24_RE,
                    _YEAR_RE,
                )
                for m in rx.finditer(bare)
            ]
            # a weekday or zone is part of a time frame only where a row reads it: one no row
            # reads (`_weekday_zone_app_words`) stays a word, so its claim fits no shape
            # (validation overseer, 2026-12-20: no must-hold wording fits a listed shape)
            unread = {w for z in unread_zone for w in z.split()}
            typed += [
                (*m.span(), "T")
                for rx in (_SHAPE_WEEKDAY_RE, _SHAPE_ZONE_RE)
                for m in rx.finditer(bare)
                if not set(m.group(0).casefold().split()) & unread
            ]
            typed += [
                (h.start(1), h.end(2) if h.group(2) else h.end(1), "T")
                for m in _TIME_RE.finditer(bare)
                if (h := _BARE_HOUR_RE.search(bare[: m.start()])) is not None
            ]
            # a named app only: the phone's own messages app is no call's app
            shown = {c.casefold() for c in self.channels()} | set(APP_ALIASES)
            shown |= {a.casefold() for names in APP_ALIASES.values() for a in names}
            # "Phone", an account's app, is also the shapes' own word ("spoke by phone")
            shown -= {CALL_CHANNEL, "native messages", "phone", "telephone"}
            shown -= {a.casefold() for a in APP_ALIASES.get("native messages", ())}
            typed += [(*sp, "A") for n in sorted(shown) for sp in self._app_mentions(bare, n)]
            typed += [(a, b, "S") for a, b in parties + phones]
            typed += [(a, b, "L") for a, b in length_spans]
            shape = _call_shape(bare, typed)  # empty: a time frame alone
            unshaped = bool(shape) and not _DIRECTION_FREE_SHAPES_RE.fullmatch(shape)
        out = plain_tokens(words, phrases, tests)
        if "connected" not in out and connected_with_object(bare):
            out.append("connected")
        # each word once, in order: the list is the drop reason an expert reads
        named = list(
            dict.fromkeys(
                [
                    # "the contacts" named after a name keeps "contacts" once (Claude review on
                    # #282)
                    *(w for w in out if not _named_in(w, [e for e in extra if e != w])),
                    *(w for w in lengths if not set(w.split()) & set(out)),
                    *(w for w in extra if w not in out and not _named_in(w, out)),
                ]
            )
        )
        # "his contact" beside "his contact number" is the same side, named once (Claude
        # review on #282)
        unread = [
            w
            for w in named
            if not (
                w.split()[-1:]
                and w.split()[-1] in _SIDE_NOUNS
                and any(v != w and v.startswith(w + " ") for v in named)
            )
        ]
        return unread or [
            w
            for w, why in (
                ("a quoted phrase no row reads", quoted),
                ("a call sentence of no direction-free shape", unshaped),
            )
            if why
        ]

    @staticmethod
    def _count_mentions(words: str) -> list[int | None]:
        """The numbers the words state as counts: digits and spoken numbers, a run of spoken
        ones ("twenty-one", "one hundred") as one, "one" only as a count ("at least one", "one
        message"), and never a length ("two minutes", "2 hours"). A number code cannot read
        ("one hundred", "dozens") is None, which no counting row counts."""
        words = _UNTESTED_LENGTH_RE.sub(" ", words)
        words = re.sub(r"(?<![\w.,:/])\d+(?:[.,]\d+)?" + _UNIT_AFTER_RE.pattern, " ", words,
                       flags=re.IGNORECASE)  # fmt: skip
        spoken = rf"(?:{_SPOKEN_NUMBERS}|dozens?|hundreds?|one)"
        out: list[int | None] = []
        for m in re.finditer(rf"\b(?:\d+(?:[.,]\d+)?|{spoken}(?:[\s-]+{spoken})*)\b", words, re.I):
            run = m.group(0)
            if run.casefold() != "one" or re.search(
                r"\b(?:least|most|than|exactly|only|just)\s+$", words[: m.start()], re.I
            ) or re.match(r"\s+(?:[^\W\d_]+\s+)?(?:messages?|texts?|calls?|times?)\b",
                          words[m.end():], re.I):  # fmt: skip
                said = " ".join(run.casefold().replace("-", " ").split())
                out.append(12 if said in ("dozen", "a dozen") else _number(said))
        return out

    def _written_recipients(self, bare: str, stated: list[tuple[int, int]]) -> list[str]:
        """The phone numbers, handles and names the expert gave a number or an account that
        the words write as the one a message went to ("to @northstar", "texted (919)
        888-7386", "+1 212 555 0122 received"), outside a kept time range's words, as
        identifiers or as written. A person is asked for by name (unbound_person)."""
        spans = [(m.group(0), *m.span()) for m in _HANDLE_RE.finditer(bare)]
        for m in _PHONE_RE.finditer(bare):
            words = m.group(0).strip(" .,-")
            if phone_digits(words) is not None:
                # the match may take the space before "(212)": the number starts after it
                start = m.start() + m.group(0).index(words)
                spans.append((words, start, start + len(words)))
        spans += self._numbers_named(bare)
        return [
            words
            for words, s, e in spans
            if not any(a <= s and e <= b for a, b in stated)
            and (
                _RECEIVED_AFTER_RE.match(bare, e)
                or _TO_BEFORE_RE.search(bare[:s])
                or _ADDRESSED_RE.search(bare[:s])
                or _done_to(bare, s, e)
                or _TOLD_RE.search(bare[:s])
            )
        ]

    def _row_names(self, p: Proposal, words: str) -> bool:
        """True when this proposal names the party these words write: the same handle, or an
        account whose identifier or display name it is, a number by its digits however the
        account writes it (`_same_number`: "+12125550122", "12125550122@s.whatsapp.net")."""
        params = p.params if isinstance(p.params, Mapping) else p.params.model_dump()
        want = _nfc(words).strip().casefold()
        digits = phone_digits(words)
        if any(_nfc(h).strip().casefold() == want for h in params.get("handles") or []):
            return True
        for account_id in params.get("account_ids") or []:
            acc = self.data.accounts.get(account_id)
            if acc is None:
                continue
            names = {_nfc(x).strip().casefold() for x in (acc.identifier, acc.display_name) if x}
            if want in names or (digits is not None and _same_number(digits, acc)):
                return True
        return False

    def _exchange_from_event(
        self,
        claim: Claim,
        para: str,
        out: list[Proposal],
        events: list[_ProposalOut],
        allowed_ids: set[str],
        call_id: str | None,
    ) -> list[Proposal]:
        """A claim that says its two sides "exchanged" messages ("the TARGET PHONE exchanged Signal
        messages with (919) 555-0142") whose model answer gave it as one event gets that event read
        as the count it is: the same parties, phone, apps, window and any count, resolved as a
        message_count (ruling R3: with no number, at least two, one each way; a stated number is
        still compared). Every check of that path still runs: the clause's every word, the words
        before it, the phones and the window. The count takes the event's place; on any refusal the
        event stays as the model gave it, and the refusal is recorded. Only with exactly one event
        and no message_count, sender or record_time kept: a record_time cannot take an unquoted
        message (`_time_rule`), so the count is the template for "exchanged messages"."""
        if "message_count" not in allowed_ids or len(events) != 1:
            return out
        if any(p.template_id in {"message_count", "sender", "record_time"} for p in out):
            return out
        if exchanged(claim.text) is None:
            return out
        (event,) = events
        try:
            made = self._resolve(
                claim, para, event.model_copy(update={"template_id": "message_count"})
            )
            parse_params("message_count", made.params)
        except (Reject, ValueError) as e:
            self._drop(
                claim, None, f"the model's event, read as the claim's exchange: {e}", call_id
            )
            return out
        if not (isinstance(made.params, dict) and made.params.get("each_way")):
            return out  # read as some other count: not the exchange this fill is for
        kept = [p for p in out if p.template_id != "event"]
        return [*kept, Proposal("message_count", made.params, is_core=True, code_made=True)]

    def _shaped(self, claim: Claim, out: list[Proposal], call_id: str | None) -> list[Proposal]:
        """The proposals whose parameters fit their template, as the builder will check them.
        The rest are dropped here, before coverage_gap and before a sender's parties are
        copied into a time range, so a sender naming two parties never counts as testing who
        sent the message."""
        kept: list[Proposal] = []
        for p in out:
            try:
                parse_params(p.template_id, p.params)
            except ValueError as e:  # pydantic's ValidationError is a ValueError
                self._drop(claim, None, f"template {p.template_id!r}: {e}", call_id)
                continue
            kept.append(p)
        return kept

    def _drop(self, claim: Claim, index: int | None, reason: str, call_id: str | None,
              records: tuple[str, ...] = ()) -> None:  # fmt: skip
        self.drops.append(FillerDrop(claim_id=claim.id, index=index, reason=reason,
                                     model_call_id=call_id, records=records))  # fmt: skip

    # -- words to typed parameters

    def _resolve(self, claim: Claim, para: str, p: _ProposalOut) -> Proposal:
        tpl = TEMPLATES[p.template_id]
        if tpl.id in CODE_ONLY_TEMPLATES:
            raise Reject(f"template {tpl.id!r} is filled by code from the claim's words only")
        texts = (claim.text, para)
        params: dict[str, Any] = {}
        code_made = False  # code filled a parameter the model left out or got wrong

        for value in [*p.people, *p.handles, *p.phones, *(a.as_written for a in p.accounts)]:
            if not _verbatim(value, *texts):
                raise Reject(f"{value!r} is not written in the claim or its paragraph")
        if p.quoted_text:
            if not _verbatim(p.quoted_text, claim.text):
                raise Reject("quoted_text is not written in the claim")
            if tpl.id in MESSAGE_TEXT_TEMPLATES:
                if not _in_quotes(p.quoted_text, claim.text):
                    raise Reject(
                        f"{p.quoted_text.strip()!r} is not inside quotation marks in the claim"
                    )
                names = [*p.people, *p.handles, *(a.as_written for a in p.accounts)]
                if any(_nfc(n.strip()) == _nfc(p.quoted_text.strip()) for n in names):
                    # 'the Teams user "ThisIs DfirTwo"': a quoted name is a party, not words.
                    raise Reject(f"{p.quoted_text.strip()!r} is a party's name, not a message")
            params["quoted_text"] = (
                _without_claims_comma(p.quoted_text, claim.text)
                if tpl.id in MESSAGE_TEXT_TEMPLATES
                else p.quoted_text.strip()
            )
        if tpl.id == "sender":
            for value in [*p.people, *p.handles, *(a.as_written for a in p.accounts)]:
                if only_addressed(value, claim.text, p.quoted_text):
                    raise Reject(
                        f"the claim writes {value.strip()!r} as the one the message went to,"
                        " not its sender"
                    )

        device_ids = [self._device(ph) for ph in p.phones]
        if device_ids:
            params["device_ids"] = sorted(set(device_ids))
        if p.people:
            params["person_ids"] = sorted({self._person(n) for n in p.people})
        elif tpl.id == "sender" and not (p.handles or p.accounts):
            # A phone scopes the search but is no party, so it does not stop this.
            writer = self.stated_sender(claim, p.quoted_text)
            if writer is not None:
                params["person_ids"] = [writer]
                code_made = True

        # a handle ("to @sms on Telegram") or an address names no app, so a channel named only
        # there is refused; one named only by a phone's name ("the WHATSAPP PHONE") is left
        # out, and the row is scoped as the claim's own words scope it (CodeRabbit on #265)
        channels = self._channels(_app_text(claim.text), p.channels, tpl.id)
        unphoned = _app_text(self._without_phone_names(_nfc(claim.text)))
        channels = [c for c in channels if self._names_channel(unphoned, c, tpl.id)]
        if tpl.id not in WHOLE_APP_TEMPLATES:
            # a plain word names no app unless written as a name: a model's Outlook on "texted
            # REYES about the outlook" is dropped, so no Outlook record passes for it
            # (CodeRabbit on #265); a count or absence on one is refused in `_bind_named_app`
            channels = [
                c
                for c in channels
                if c.strip().casefold() not in _PLAIN_WORD_APPS
                or self._written_as_name(unphoned, c.strip())
            ]
        if channels:
            params["channels"] = channels

        # a contact's number as a handle is code's own (`_saved_contact`), never a model's
        takes_handles = "handles" in tpl.allowed and tpl.id != "contact_entry"
        account_ids: set[str] = set()
        handles = [h.strip() for h in p.handles]
        named: set[str] = set()  # people the model wrote as accounts
        named_on: set[str] = set()  # the apps it wrote them on
        own_ids: set[str] = set()  # a phone's own accounts, the phone written as an account
        text_apps: set[str] = set()  # the phone's messaging app a text's number was read on
        for acc in p.accounts:
            acc = self._call_log_account(acc, claim.text, tpl.id)
            read_as = self._text_message_account(acc, claim.text, tpl.id, channels)
            if read_as is not acc:
                text_apps.add(read_as.app)
                acc = read_as
            try:
                account_ids |= self._accounts(
                    acc, device_ids, claim.text, one_number=tpl.id != "contact_entry"
                )
            except Reject:
                # Words the case holds no account identifier under may still name a party:
                # - a person the expert created ("SUBJECT-1" on Signal): the claim names the
                #   person, whose accounts the checks take from confirmed stipulations and
                #   links, never from the words;
                # - "@northstar", a handle, where the template takes handles: the checks
                #   resolve it from the data (exactly one account, or the party is left
                #   unresolved);
                # - the display name of exactly one account on that app ("ThisIs DfirTwo" on
                #   Skype). A name several accounts carry is refused: they are never merged.
                # Anything else fails.
                written = acc.as_written.strip()
                own = self._own_accounts(written, acc.app, claim.text)
                if own:
                    # "the TARGET PHONE's Kik account": the phone's own accounts on that app,
                    # as the phone recorded them, never its owner's wider links.
                    account_ids |= own
                    own_ids |= own
                    continue
                person = self._person_named(written) if "person_ids" in tpl.allowed else None
                if person is not None:
                    theirs = person_party(self.data, person).keys
                    same = self._accounts_named(acc, device_ids, claim.text, one=False)
                    if any(self.data.accounts[a].key not in theirs for a in same):
                        raise Reject(
                            f"{written!r} names a person and a {acc.app} account that is not"
                            " confirmed as theirs"
                        ) from None
                    # The app the model wrote the person on scopes their accounts, as the
                    # channel it is, which the claim must name; without it a message on any of
                    # their apps would do (Codex on #152).
                    (on,) = self._channels(
                        _app_text(self._without_phone_names(_nfc(claim.text))), [acc.app], tpl.id
                    )
                    if channels and on not in channels:
                        raise Reject(
                            f"{written!r} is written on {on}, which the proposal's channels"
                            " leave out"
                        ) from None
                    named.add(person)
                    named_on.add(on)
                    continue
                if takes_handles and (written.startswith("@") or written in handles):
                    if written not in handles:
                        handles.append(written)
                    continue
                by_name = self._accounts_named(acc, device_ids, claim.text)
                if not by_name:
                    raise
                account_ids |= by_name
        if own_ids and account_ids - own_ids and tpl.id in TWO_SIDED_TEMPLATES:
            # The checks read every account id as one party, so the phone's side and the other
            # cannot both be accounts: 'no Wickr contact between the TARGET PHONE and X'. The
            # phone's side is its owner by confirmed stipulation, only when that person is
            # exactly the phone's own accounts (PAST-30: the phone as an account).
            owner = self._exact_owner(own_ids)
            if owner is None:
                raise Reject(
                    "the phone and another party are both written as accounts, and no person"
                    " is exactly the phone's own accounts"
                )
            account_ids -= own_ids
            code_made = True
            named.add(owner)
            named_on |= {self.data.accounts[a].app for a in own_ids}
        if named:
            params["person_ids"] = sorted(set(params.get("person_ids", [])) | named)
            if not channels:
                params["channels"] = sorted(named_on, key=str.lower)
        if text_apps and not params.get("channels"):
            # The search stays on the app the number was read on: a quoted text found on
            # another app has a sender on that app, which would read as someone else.
            params["channels"] = sorted(text_apps, key=str.lower)
        if handles:
            if not takes_handles:
                raise Reject(f"template {tpl.id!r} does not take handles")
            params["handles"] = handles  # the checks resolve them from the data
        if account_ids:
            params["account_ids"] = sorted(account_ids)
        if tpl.id in WHOLE_APP_TEMPLATES and (
            swap := self._as_services(
                claim.text,
                params.get("channels")
                or sorted({self.data.accounts[a].app for a in account_ids}, key=str.lower),
            )
        ):
            # "175 iMessages from X" on an app that holds iMessage and SMS together: the count
            # reads the iMessage service the case stores there (`_service_scope`). With no
            # channel given, an account on such an app is searched on the services alone, not
            # on every app (which would count or fail on the SMS beside them).
            params["channels"] = (
                swap if params.get("channels") else [c for c in swap if c in _SERVICE_KINDS]
            )
        elif tpl.id in WHOLE_APP_TEMPLATES:
            # However an account was found, on an app that holds more than the claim's word
            # names a count would count, and an absence fail on, messages it does not name.
            for app in sorted({self.data.accounts[a].app for a in account_ids}, key=str.lower):
                said = [w for w in APP_ALIASES.get(app.casefold(), ()) if _has_alias(claim.text, w)]
                if app.casefold() in WIDER_APPS and said:
                    shown = _as_written(claim.text, said[0])
                    raise Reject(
                        f"{app!r} holds more than the claim's {shown!r} names, so no count or"
                        " absence is read on its accounts"
                    )

        if tpl.id == "message_count" and len(device_ids) == 1:
            # "the TARGET PHONE exchanged Signal messages with (919) 555-0142": the phone the
            # claim writes as one side is that side, through its exact owner.
            code_made |= self._phone_side(claim.text, p.count, params, device_ids[0])

        if (
            tpl.id == "record_time"
            and not p.quoted_text
            and not (params.get("person_ids") or account_ids or handles)
            and any(_has_word(_unquoted(claim.text), w) for w in CHANNEL_WORDS["call"])
        ):
            # A call the model named without its parties: code reads them from the claim.
            app = self._call_app(claim.text, params.get("channels", []))
            people, accounts, phone = self._call_parties(
                claim, device_ids, app, phone_is_side=self._phone_is_a_side(claim, app, device_ids)
            )
            code_made = True
            params["channels"] = sorted({CALL_CHANNEL, app}, key=str.lower)
            if phone and not device_ids:
                # The phone the claim writes scopes the search, and gives the window its zone.
                device_ids = phone
                params["device_ids"] = phone
            if people:
                params["person_ids"] = people
            if accounts:
                params["account_ids"] = accounts

        counted = self._count_words(claim.text)
        if p.count is not None and tpl.id == "record_time" and counts_calls(counted, p.count.value):
            pass  # a time range takes no count; code adds the count of calls (_add_call_count)
        elif p.count is not None:
            sent = sent_form(claim.text, p.count.value) if tpl.id == "message_count" else None
            params["count_op"] = count_op(counted, p.count.value, one_way=sent is not None)
            params["expected_count"] = p.count.value
            if sent is not None:
                # "SUBJECT-2 sent SUBJECT-1 three messages": only that side's (ruling R2)
                self._quotes_name_sides(claim.text, params)
                self._phones_kept(claim.text, params)
                words = _unquoted(_flat(_nfc(claim.text)))
                lead = len(words) - len(words.lstrip())
                sent_at = _SENT_FORM_RE.match(words.strip())
                if sent_at is None:
                    raise Reject("the claim's sent form could not be placed")
                self._plain_prefix(claim.text, lead + sent_at.start("subject"))
                params["sent_by"] = self._sent_by(sent, params)
                code_made = True
            if tpl.id == "message_count" and counts_calls(counted, p.count.value):
                self._count_calls(claim, params)
                # The phone it may read from the claim gives the window its zone (Codex on #169).
                device_ids = list(params.get("device_ids", device_ids))
                code_made = True

        between = exchanged(claim.text) if tpl.id == "message_count" else None
        if between is not None and not counts_calls(
            counted, p.count.value if p.count is not None else -1
        ):
            # "exchanged messages": at least one message each way (ruling R3). With no number,
            # that is at least two messages; a stated number is still compared.
            if p.count is None:
                apps = _app_words(params)
                if states_a_count(counted) or set(_words(between).split()) - apps - {"text"}:
                    # "exchanged exactly three ..." or "exchanged dozens of ...": a count the
                    # model did not give is not read as "at least two" (Codex on #172)
                    raise Reject("the claim states how many messages; the model gave no count")
                params["count_op"], params["expected_count"] = "ge", 2
            self._quotes_name_sides(claim.text, params)
            self._phones_kept(claim.text, params)
            words = _unquoted(_flat(_nfc(claim.text)))
            self._plain_prefix(claim.text, _exchange_clause_start(words))
            if extra := self._limits_on_exchange(claim.text, params):
                # "exchanged Telegram messages in Spanish": the check reads no language,
                # content or attachment, so it would count every message (Codex on #172)
                raise Reject(
                    "the exchange is limited by words the check does not read"
                    f" ({_as_written(claim.text, extra)!r})"
                )
            params["each_way"] = True
            code_made = True
        if tpl.id == "message_count" and not device_ids:
            # "the TARGET PHONE exchanged Signal messages with ...": the phone the claim writes
            # is the one whose records are counted.
            written = sorted(self._written_phones(_unquoted(_nfc(claim.text))))
            if len(written) == 1:
                device_ids = params["device_ids"] = written
                code_made = True

        if p.duration is not None:
            if not _verbatim(p.duration.as_written, claim.text):
                raise Reject("the duration's words are not written in the claim")
            params["duration_s"] = duration_range(p.duration.as_written, claim.text)
            self._check_names(claim.text, tpl.id, "duration")
        elif (
            tpl.id == "record_time"
            and CALL_CHANNEL in params.get("channels", [])
            and not params.get("quoted_text")
            and answered_call(claim.text)
        ):
            # "SUBJECT-2 answered a call from (919) 752-3033 at 10:43": a call of at least one
            # second (policy P1), which the time check fails when every call between the two
            # in the window has a length outside it
            params["duration_s"] = ANSWERED_S
            code_made = True

        if (
            tpl.id == "no_contact"
            and set(params.get("channels") or ()) & SERVICE_CHANNELS
            and _unquoted(_nfc(claim.text)) != _nfc(claim.text)
        ):
            # 'no "urgent" iMessages with X', both sides given: the quoted words narrow the
            # service's messages, which the absence check reads every one of (CodeRabbit on
            # #289; `_absence_parties` refuses it when code reads the sides)
            raise Reject("no contact: the claim quotes words the absence check cannot read")
        if tpl.id == "no_contact" and not (params.get("person_ids") or account_ids or handles):
            # "The TARGET PHONE never communicated with (919) 555-0142": the model named the
            # phone but no party; code reads both from the claim (validation ruling R5).
            device_ids = self._absence_parties(claim, params, device_ids, para)
            code_made = True
        elif (
            tpl.id == "no_contact"
            and not handles
            and len(params.get("person_ids", [])) + bool(account_ids) == 1
            and self._written_phones(_unquoted(_nfc(claim.text)))
        ):
            # "... between the TARGET PHONE and (212) 555-0144": the model named the phone and
            # one other party; the phone is the other side, as its own accounts.
            device_ids = self._phone_as_party(claim, params, device_ids, para)
            code_made = True
        elif tpl.id == "no_contact" and calls_alone(claim.text):
            # A call-only absence is read only on the two sides `_absence_parties` takes from
            # the claim's own words, which also checks them for any word beyond a call log and
            # reads a number on every app's calls. Two sides the model gave skip both, so a
            # topic ("no calls about the car") or another app's calls with the number would go
            # unread (CodeRabbit on #287).
            raise Reject(
                "no contact by call: code reads a call-only absence only on the two sides the"
                " claim writes"
            )
        if tpl.id == "no_contact" and not one_absence_period(
            bare_claim := _unquoted(_nfc(claim.text)), self._party_name_spans(bare_claim)
        ):
            # "no contact with REYES on March 7, 2026 or March 14, 2026": whoever names the
            # parties, one window may not cover every listed day (CodeRabbit on #287).
            raise Reject("no contact: the claim lists days or ranges one window may not cover")
        open_range = tpl.id == "no_contact" and _open_range_wording(_unquoted(_nfc(claim.text)))
        if open_range and not device_ids:
            # "On dev:item1, there was no contact between PETROV and REYES before ...": the
            # phone the claim writes scopes the range (Codex on #169).
            written = sorted(self._written_phones(_unquoted(_nfc(claim.text))))
            if len(written) == 1:
                device_ids = params["device_ids"] = written
        if open_range and len(device_ids) == 1:
            # "before May 1, 2023", "never": the range runs to the extraction's own edge, which
            # code reads from the records, never the model (validation ruling R5).
            params["window"] = self._open_range(claim, device_ids, para)
            code_made = True
        elif p.window is not None and "window" not in tpl.allowed:
            pass  # a sender is picked by its words and party; the time is record_time's job
        elif p.window is not None:
            try:
                params["window"] = self._window(
                    claim.text,
                    para,
                    p.window,
                    device_ids,
                    tpl.id,
                    p.quoted_text,
                    said_in=claim.paragraph_id,
                )
            except StrayZone:
                raise  # no other range of this claim's is known to be in that zone either
            except Reject as refused:
                # The model's range is refused; use the range the claim states that day.
                try:
                    params["window"] = self._stated(
                        claim, para, device_ids, tpl.id, p.window.start, p.quoted_text
                    )
                    code_made = True
                except Reject as e:
                    raise Reject(f"{refused}, and {e}") from None
        elif "window" in tpl.required:
            params["window"] = self._stated(claim, para, device_ids, tpl.id, None, p.quoted_text)
            code_made = True

        if (
            tpl.id == "person_identity"
            and not account_ids
            and not handles
            and not params.get("window")
            and not params.get("quoted_text")
            and claim.claim_type in _CHECKED_TYPES
        ):
            # only beside the rows that decide a communication, timing or count claim: for an
            # identity claim the row is the claim itself, and it goes to the expert; and never
            # a row with a time or a message, which says who held the phone then, not who owns
            # it (Claude review on #273)
            self._owner_identity_names_nothing(
                list(params.get("person_ids", [])),
                list(params.get("device_ids", device_ids)),
                list(params.get("channels", [])),
            )

        if tpl.id == "sender" and (why := self._not_the_writer(claim, p)):
            raise Reject(why)
        return Proposal(p.template_id, params, is_core=True, code_made=code_made)

    def _exactly_owned(self, person: str) -> set[str]:
        """The phones this person is the one confirmed owner of, with their own accounts
        exactly the person's party (as `_exact_owner` reads one phone): none for a person whose
        accounts are more than one phone's own (a second phone's, or a confirmed link to an
        account off the phone), whose row is then kept. Accounts are compared by key, so a
        second phone holding only the same keys adds none."""
        devices = {did for _, did, _, status in self.data.stipulations if status == "confirmed"}
        return {d for d in devices if self._exact_owner_of(d) == person}

    def _owner_identity_names_nothing(
        self, person_ids: list[str], device_ids: list[str], channels: list[str]
    ) -> None:
        """A person_identity naming no account and no handle, only one person who is the one
        confirmed owner of a phone ("The account belongs to SUBJECT-1"), says nothing the
        stipulation does not: the expert already confirmed that the phone's own accounts are
        that person's, and the checks read them so. No check or reviewer could test it, yet
        as a core assumption it keeps the claim unproven whatever its checks find (validation
        v4 D077, coverage recount 2026-11-21). It is refused, so the claim is decided by the
        rows that name accounts; rule 3e still needs one of them to be an identity row.
        The row is kept, for the expert, when it could say more than the stipulation: a
        person who is no phone's one owner (none, or a phone shared with another owner), a
        phone it names that those people do not own so, or an app on which none of their own
        phones holds an account ("Item 2's account belongs to PETROV" when PETROV owns Item 1;
        Claude review on #273)."""
        if len(person_ids) != 1:
            # one person only: with two, a phone or app one of them owns says nothing of the
            # other (Claude review on #273)
            return
        phones = self._exactly_owned(person_ids[0])
        if not phones:
            return
        if any(d not in phones for d in device_ids):
            return
        apps = {
            a.app.casefold()
            for a in self.data.accounts.values()
            if a.device_id in (set(device_ids) or phones)
        }
        if any(c.casefold() != CALL_CHANNEL and c.casefold() not in apps for c in channels):
            return
        raise Reject(
            "person_identity names no account or handle, only a phone's one owner by confirmed"
            " stipulation, which already ties the phone's own accounts to them"
        )

    def _side_names(self, params: dict[str, Any]) -> list[str]:
        """The names a count's accounts side is written by: its handles, and its accounts'
        identifiers and display names."""
        found = [self.data.accounts[a] for a in params.get("account_ids", [])]
        return [
            *params.get("handles", []),
            *(x for a in found for x in (a.identifier, a.display_name) if x),
        ]

    def _quotes_name_sides(self, claim_text: str, params: dict[str, Any]) -> None:
        """Raises Reject when a direction count's claim puts in quotation marks anything but a
        side's name: 'exchanged "urgent" messages' limits the messages by what they say, which
        the count check does not read, and the direction readers do not see quoted words."""
        names = {_nfc(n).strip().casefold() for n in self._side_names(params) if n.strip()}
        for m in _QUOTE_SPAN_RE.finditer(_flat(_nfc(claim_text))):
            inner = _nfc(m.group(0)[1:-1]).strip()
            if inner.casefold() not in names:
                raise Reject(f"the claim quotes words the count does not read ({inner!r})")

    def _phone_side(
        self, claim_text: str, count: _Count | None, params: dict[str, Any], device: str
    ) -> bool:
        """Makes the phone the claim writes as a side of a message count that side, through its
        owner by confirmed stipulation, when the model named only the other side: "the TARGET
        PHONE exchanged Signal messages with (919) 555-0142", "the TARGET PHONE's Kik account
        sent ten messages to <account>". Only in the two direction forms, whose every word is
        then read (`_sent_by`, `_limits_on_exchange`), and only when the owner is exactly the
        phone's own accounts, as for a count of calls (`_count_calls`). In the "exchanged"
        form the phone must stand as a side, at the clause's start or after "with" or "and":
        "X exchanged messages on the TARGET PHONE" names where, not with whom. Returns True
        when it added the side."""
        if count is not None and counts_calls(self._count_words(claim_text), count.value):
            return False  # a count of calls reads its phone's side in _count_calls
        people = list(params.get("person_ids", []))
        if len(people) + bool(params.get("account_ids") or params.get("handles")) != 1:
            return False
        if count is not None and sent_form(claim_text, count.value) is not None:
            pass  # `_sent_by` reads where the phone is written, as sender or recipient
        elif exchanged(claim_text) is not None:
            words = _unquoted(_flat(_nfc(claim_text)))
            clause = words[_exchange_clause_start(words) :]
            spans = self._phone_spans(clause)
            if len(spans) != 1 or spans[0][0] != device:
                return False
            if not _PHONE_SIDE_BEFORE_RE.search(clause[: spans[0][1]]):
                return False
        else:
            return False
        own = {a.id for a in self.data.accounts.values() if a.device_id == device}
        owner = self._exact_owner(own) if own else None
        if owner is None or owner in people:
            return False
        params["person_ids"] = sorted({*people, owner})
        return True

    def _plain_prefix(self, claim_text: str, clause_start: int) -> None:
        """Raises Reject when the words before the direction's clause hold anything but its date,
        time and phone (`_PREFIX_WORDS`): "On March 21, in Spanish, PETROV sent ..." limits the
        messages before the clause is read (Codex on #172)."""
        words = _unquoted(_flat(_nfc(claim_text)))
        prefix = list(words[:clause_start])
        for _, start, end in self._phone_spans("".join(prefix)):
            prefix[start:end] = " " * (end - start)
        for w in _words("".join(prefix)).split():
            if not (w in _PREFIX_WORDS or w in _MONTHS or w in _WEEKDAYS or w.isdigit()):
                shown = _as_written(claim_text, w)
                raise Reject(f"the claim limits the messages before the count ({shown!r})")

    def _phones_kept(self, claim_text: str, params: dict[str, Any]) -> None:
        """Raises Reject when the claim writes a phone the count does not search: "exchanged
        ... on dev:p1 and dev:p2" counted on dev:p1 leaves dev:p2 untested (Codex on #172).
        With no phone given, the one the claim writes is the one searched."""
        written = self._written_phones(_unquoted(_nfc(claim_text)))
        scope = set(params.get("device_ids") or [])
        if (scope and not written <= scope) or (not scope and len(written) > 1):
            raise Reject("the claim writes a phone the count does not search")

    def _limits_on_exchange(self, claim_text: str, params: dict[str, Any]) -> str | None:
        """The first word of the clause that says "exchanged" that is not a side, a phone, the
        count, the app or a plain joining word; None when there is none. The sides are the
        assumption's persons by name and its accounts by identifier, display name or number."""
        claim_text = _plain_bounds(claim_text)
        words = _unquoted(_flat(_nfc(claim_text)))
        # The whole clause from "exchanged" to the end, commas and all: "... in Spanish, on
        # dev:p1." keeps "in Spanish" in it (Codex on #172). A side's name in quotation marks
        # ('the GroupMe user "DFIR Two"') is read as written; other quoted words refuse the
        # count before this (`_quotes_name_sides`) and stay blank here.
        named = _unquoted(_names_unquoted(_flat(_nfc(claim_text)), self._side_names(params)))
        clause = named[_exchange_clause_start(words) :]
        left = list(clause)
        spans = [s for _, *s in self._phone_spans(clause)]
        # Only the assumption's own sides: "... with SOKOLOV" names a third party the count
        # would leave out (Codex on #172).
        people = set(params.get("person_ids", []))
        for pid, found in self._person_spans(clause).items():
            if pid in people:
                spans += found
        found = [self.data.accounts[a] for a in params.get("account_ids", [])]
        idents = [x for a in found for x in (a.identifier, a.display_name)]  # "Reyes D (+1...)"
        for i in [*idents, *params.get("handles", [])]:
            if i and i.strip():
                spans += _ident_spans(clause, i)
        for a in found:  # "the BURNER" for its number, as the expert named it
            spans += self._named_spans(clause, a.id)
        # a WhatsApp id is its number, as `_accounts` found it (ruling R6)
        numbers = {d for i in idents if i and (d := ident_digits(i)) is not None}
        written_numbers = set()
        for m in _PHONE_RE.finditer(clause):
            if (d := phone_digits(m.group(0).strip(" .,-"))) is not None:
                if d not in numbers:
                    return m.group(0).strip()  # a number no side holds: a third party
                spans.append(m.span())
                written_numbers.add(d)
        for a in found:
            names = [x for x in (a.identifier, a.display_name) if x and x.strip()]
            if (
                not any(_ident_spans(clause, x) for x in names)
                and not any(ident_digits(x) in written_numbers for x in names)
                and not self._named_spans(clause, a.id)
            ):
                # An account the clause does not write: the count would credit its messages
                # to a side the claim names otherwise (Codex on #172).
                raise Reject("the exchange's count holds an account the claim does not write")
        for h in params.get("handles", []):
            if not (h and h.strip() and _ident_spans(clause, h)):
                raise Reject("the exchange's count holds an account the claim does not write")
        for start, end in spans:
            left[start:end] = " " * (end - start)
        apps = _app_words(params)
        plain = apps | _PLAIN_EXCHANGE_WORDS
        rest = [w for w in _RECIPROCAL_RE.sub(" ", _words("".join(left))).split() if w not in plain]
        for w in rest:
            if not (_count_word(w) or _plain_noun(w, apps)):
                return w
        if _numbers_in(rest) > 1:
            return " ".join(w for w in rest if _count_word(w))  # a range (Codex on #172)
        return None

    def _sent_by(self, sent: tuple[str, str], params: dict[str, Any]) -> list[str]:
        """The side the claim's subject names as sender ("SUBJECT-2 sent ..."): one person
        written by name or as the phone they exactly own ("the TARGET PHONE's Kik account"), or
        the accounts by identifier. The subject holds nothing else, the other side is written
        after "sent" and the sender is not, and no side is written as someone's or someone
        acted for ("PETROV's lawyer", "a friend of REYES"). Raises Reject otherwise."""
        subject, rest = sent
        people = list(params.get("person_ids", []))
        accounts = list(params.get("account_ids", []))
        handles = list(params.get("handles", []))
        idents = [self.data.accounts[a].identifier for a in accounts] + handles

        def mentions(text: str) -> list[tuple[str, int, int, bool]]:
            """(side, start, end, by_phone) for each mention of a side; 'accounts' is the
            accounts side."""
            out = [
                (pid, s, e, False)
                for pid, found in self._person_spans(text).items()
                if pid in people
                for s, e in found
            ]
            for did, s, e in self._phone_spans(text):
                own = {a.id for a in self.data.accounts.values() if a.device_id == did}
                if own and (owner := self._exact_owner(own)) in people:
                    out.append((owner, s, e, True))
            for i in idents:
                if i and i.strip():
                    # whole only: "7001002" inside "70010023" is another account (Codex on #172)
                    out += [("accounts", s, e, False) for s, e in _ident_spans(text, i)]
            for a in accounts:  # "the BURNER sent ...", for the number the expert named
                out += [("accounts", s, e, False) for s, e in self._named_spans(text, a)]
            # one number written another way ("+1 (212) 555-0122" for +12125550122; R6)
            numbers = {d for i in idents if i and (d := ident_digits(i)) is not None}
            for m in _PHONE_RE.finditer(text):
                if phone_digits(m.group(0).strip(" .,-")) in numbers:
                    out.append(("accounts", *m.span(), False))
            # "Marcus Reyes" holds "Reyes": only the outermost mention counts (Codex on #172)
            return [
                m
                for m in out
                if not any(o[1] <= m[1] and m[2] <= o[2] and o[2] - o[1] > m[2] - m[1] for o in out)
            ]

        def sides(text: str, recipient: bool = False) -> set[str]:
            found = mentions(text)
            for _, start, end, by_phone in found:
                if (not by_phone and _NOT_A_PARTY_AFTER.match(text, end)) or (
                    _NOT_A_PARTY_BEFORE.search(text[:start])
                ):
                    raise Reject(f"{text[start:end]!r} may not be a side of the count")
                if recipient and not _RECIPIENT_BEFORE_RE.search(_strip_kind(text[:start])):
                    # "sent ... while REYES was abroad": REYES is not whom it went to
                    raise Reject(f"{text[start:end]!r} is not written as the recipient")
            return {side for side, *_ in found}

        apps = _app_words(params)

        def _strip_kind(before: str) -> str:
            """The words before a mention without a trailing kind ("the Kik account <id>")."""
            words = before.rstrip().split(" ")
            while words and _words(words[-1]).strip() in apps | {"account", "user", "number"}:
                words.pop()
            return " ".join(words) + " "

        sender = sides(subject)
        if len(sender) != 1 or (sender == {"accounts"} and (handles or not accounts)):
            raise Reject("the claim's sender is not exactly one side of the count")
        left = list(subject)
        for _, start, end, _ in mentions(subject):
            left[start:end] = " " * (end - start)
        if not set(_words("".join(left)).split()) <= {"the", "s", "account", "user"} | apps:
            # "PETROV and his lawyer sent ...", "then PETROV sent ...": not one plain sender
            raise Reject("the claim's sender is written with other words")
        if joiner := _CLAUSE_JOINER_RE.search(rest):
            raise Reject(f"the claim joins another clause after 'sent' ({joiner.group(0)!r})")
        other = sides(rest, recipient=True)
        unnamed = [
            pid for pid, found in self._person_spans(rest).items() if pid not in people and found
        ]
        if not other or other & sender or unnamed:
            raise Reject("the claim does not write the sender on one side and the other after")

        def written(text: str) -> set[str]:
            """The accounts whose identifier or number the text writes whole."""
            out = set()
            for a in accounts:
                i = (self.data.accounts[a].identifier or "").strip()
                d = ident_digits(i) if i else None
                if i and (_ident_spans(text, i) or self._named_spans(text, a)):
                    out.add(a)
                elif d is not None and any(
                    phone_digits(m.group(0).strip(" .,-")) == d for m in _PHONE_RE.finditer(text)
                ):
                    out.add(a)
            return out

        for side, text in ((sender, subject), (other, rest)):
            if "accounts" in side and written(text) != set(accounts):
                # "7001002 sent ..." with 7001001 also given: a count of both would credit a
                # message from the one the claim does not write (Codex on #172)
                raise Reject("the claim writes only some of the accounts on that side")
        left = list(rest)
        for _, start, end, _ in mentions(rest):
            left[start:end] = " " * (end - start)
        plain = apps | {"to", "the", "account", "user", "number", "exactly", "only", "at", "least"}
        plain |= {"most", "a", "total", "of"}
        rest_words = [w for w in _words("".join(left)).split() if w not in plain]
        extra = [w for w in rest_words if not _count_word(w) and not _plain_noun(w, apps)]
        if _numbers_in(rest_words) > 1:
            # "sent REYES one to two messages": a range, not the one count (Codex on #172)
            raise Reject("the claim writes more than one number for the count")
        if extra:
            # "sent REYES one message about the delivery": the check reads no subject or other
            # limit on the messages, so it would count them all (Codex on #172)
            raise Reject(
                "the count is limited by words the check does not read"
                f" ({_as_written(rest, extra[0])!r})"
            )
        (side,) = sender
        return sorted(accounts) if side == "accounts" else [side]

    def _stated(
        self,
        claim: Claim,
        para: str,
        device_ids: list[str],
        template_id: str,
        near: str | None,
        quote: str = "",
    ) -> Any:
        """The claim's own stated range: the one on the model's start day, or its only one.
        Raises Reject when there is none, or more than one could be meant."""
        if template_id == "no_contact" and any(
            _has_word(claim.text, w) for w in ("first", "last", "earliest", "latest")
        ):
            # "first made contact on March 12" means none before it, not none that day.
            raise Reject("the claim's range for no contact is not a plain stated range")
        if _times_one_act_from_another(claim.text):
            raise Reject(
                "the claim times one act from another, so its stated time is not this one's"
            )
        if _times_what_it_refers_to(claim.text):
            raise Reject(
                "the claim says what a message refers to, so its stated time may be that act's"
            )
        if year := unread_year(claim.text):
            raise Reject(year)
        stated = stated_windows(claim.text, para)
        unread = stated is None
        if stated is None:
            part = stated_part_day(claim.text, para)
            if part is not None and template_id in ("record_time", "caller"):
                # "After 9 p.m. on March 12": as the claim writes it, since a later day is after
                # it too, unlike "On March 12, after 9 p.m." (`loose_time`)
                m = _TIME_THEN_DATE_RE.search(_unquoted(claim.text))
                part = part if m is None else replace(part, raw=m.group(0))
            stated = [part] if part is not None else []
        tied = event_windows(claim.text, self._events())
        if tied is None and not stated:
            raise Reject("the claim's tie to a defined event is not one code reads")
        if tied and not stated and (unread or date_mentions(claim.text)):
            # "On March 22, the day after the RAID" with no year code can pick: the date the
            # claim writes is never dropped for the event's day (Codex on #201)
            raise Reject("the claim writes a date code cannot read beside its tie to an event")
        if tied and stated:
            # "On March 23, 2026, two days after the KEDZIE YARD theft": read only when the
            # claim's own date is the event's day it names.
            if {(w.start, w.end) for w in stated} != {(w.start, w.end) for w in tied}:
                raise Reject("the claim's date and its tie to a defined event are not one day")
        elif tied:
            if len(tied) != 1:  # two tied days: never picked by the model's day
                raise Reject("the time range is not one the claim plainly states")
            (w,) = tied
            if _tested(template_id) and _states_seconds(_unquoted(_flat(_nfc(claim.text)))):
                # "the day after the RAID, at 2026-03-12T21:14:05Z": a whole day would pass a
                # message at any second of it (CodeRabbit on #265)
                raise Reject(
                    "the claim states a time to the second, which a range in minutes does not test"
                )
            text = _unquoted(_flat(_nfc(claim.text)))
            at = text.find(_flat(_nfc(w.raw)))
            if _tested(template_id) and (at < 0 or touching_words.turned_round(text, at)):
                # "on any day but the day after the RAID"
                raise Reject("the claim takes the event's day out, or names one of several")
            # A day code reads from the expert's event, not from words the claim writes, so it
            # is not a date check_window can find in the claim (case_events, schema 0.7.0).
            return self._zoned_window(
                None, w.start, w.end, device_ids, w.raw, said_in=claim.paragraph_id
            )
        if near is not None and len(stated) > 1:
            try:
                day = datetime.fromisoformat(near).date()
            except ValueError:
                day = None
            stated = [w for w in stated if w.start.date() == day]
        if template_id in _OTHER_ACT_TEMPLATES:
            # After the model's day is picked, so the other day is never taken in its place:
            # "arranged by text to meet at 7 p.m. on Thursday, October 30": the range the
            # meeting was set for is not the claim's own, here as in `_window` (agents thread
            # on #255: the fallback brought the refused meeting time back).
            own = [
                w
                for w in stated
                if not time_of_another_act(w.raw, claim.text, planned_only=template_id == "event")
            ]
            if stated and not own:
                raise Reject("the claim's stated range is the time of another act it names")
            stated = own
        if len(stated) != 1:
            raise Reject("the time range is not one the claim plainly states")
        (w,) = stated
        if _clock_time_of_another_act(claim.text, w.raw, quote, self._names_written(claim.text)):
            raise Reject(
                "the claim times one act from another, so its stated time is not this one's"
            )
        check_window(
            w.start,
            w.end,
            w.raw,
            claim.text,
            para,
            template_id,
        )
        self._check_names(claim.text, template_id, "date")
        return self._zoned_window(
            w.zone,
            w.start,
            w.end,
            device_ids,
            w.raw,
            w.stated,
            text=claim.text,
            said_in=claim.paragraph_id,
        )

    def the_quote(self, claim: Claim, out: list[Proposal]) -> str | None:
        """The one message the claim quotes, word for word, or None.

        The quoted words a kept proposal already uses (verified verbatim and inside quotation
        marks) are that message when all such proposals use the same words and those words
        lie in a quote that is a message. With none, the claim must hold exactly one quoted
        span that is not a name (a person the expert created, or an account's identifier or
        display name: 'the Teams user "ThisIs DfirTwo"'), led by what leads a message
        (_MESSAGE_CUE_RE: "PETROV wrote: ...", "a message reading ...", not "saved as ..."),
        on one line. Two such quotes, or any doubt, give None: code never picks one."""
        return self._quote_and_why(claim, out)[0]

    def _quote_and_why(self, claim: Claim, out: list[Proposal]) -> tuple[str | None, str]:
        """`the_quote`, and when it is None, why: what the claim quotes that is not one
        message, so a refusal names the real cause."""
        text, names = _nfc(claim.text), self._names(claim.text)
        quoted = [m for m in _QUOTE_SPAN_RE.finditer(_flat(text)) if m.group(0)[1:-1].strip()]
        spans = [m.span() for m in quoted if m.group(0)[1:-1].strip().casefold() not in names]
        messages = [(s, e) for s, e in spans if _MESSAGE_CUE_RE.search(text[:s])]
        used = {
            str(p.params["quoted_text"])
            for p in out
            if p.template_id in MESSAGE_TEXT_TEMPLATES
            and isinstance(p.params, dict)
            and p.params.get("quoted_text")
        }
        if used:
            # The model's words, when they lie in a quote that is a message.
            if len(used) != 1:
                return None, "the kept assumptions quote different words"
            (words,) = used
            if any(_flat(_nfc(words)) in _flat(text)[s + 1 : e - 1] for s, e in messages):
                return words, ""
            return None, f"{words!r} is not inside a quote the claim marks as a message"
        if not quoted:
            return None, "the claim quotes no words"
        if not spans:
            return None, "the claim's only quoted words are a name, not a message"
        if len(messages) > 1:
            return None, f"the claim quotes {len(messages)} messages; code never picks one"
        if len(spans) != 1 or len(messages) != 1:
            return None, (
                "no single quote is led by what marks a message (a verb of writing, a word for"
                " a message, or a colon)"
            )
        start, end = messages[0]
        words = _without_claims_comma(text[start + 1 : end - 1], text)
        if "\n" in words or "\r" in words or not words:
            return None, "the quoted message is empty or runs over two lines"
        return words, ""

    def _events(self) -> list[case_events.CaseEvent]:
        """The defined events code may date a claim by (case_events.readable), read once."""
        if self._case_events is None:
            self._case_events = case_events.readable(self.conn)
        return self._case_events

    def _names(self, text: str = "") -> set[str]:
        """Every name a quote must not be read as a message for: persons the expert created
        (whole and last name, and each alias whole) and accounts' identifiers and display
        names, casefolded."""
        names: set[str] = set()
        for full, aliases in person_names(self.conn).values():
            parts = _nfc(full.strip()).casefold().split()
            names |= {" ".join(parts), *parts[-1:]}
            names |= {
                x for a in aliases for x in (" ".join(_nfc(a).casefold().split()), alias_key(a))
            }
        for a in self.data.accounts.values():
            names |= {_nfc(x.strip()).casefold() for x in (a.identifier, a.display_name) if x}
        # A quote in the text that writes a whole alias in another spelling the alias matcher
        # reads ("SUBJECT—1" for SUBJECT-1), as _person reads it (Codex on #186).
        aliases = [a for _, theirs in person_names(self.conn).values() for a in theirs]
        for flat in {_nfc(text), _flat(_nfc(text))}:
            for m in _QUOTE_SPAN_RE.finditer(flat):
                words = m.group(0)[1:-1].strip()
                if words and any(alias_spans(a, words) == [(0, len(words))] for a in aliases):
                    names.add(words.casefold())
        return names

    def _add_sender(
        self, claim: Claim, out: list[Proposal], allowed_ids: set[str]
    ) -> list[Proposal]:
        """A claim that quotes a message and names its writer ("PETROV wrote to REYES: ...")
        but got no sender assumption gets it from code: the claim's one quoted message
        (`the_quote`) sent by the person `stated_sender` reads, or by the party
        `received_from` reads, on the one app the claim names if it names one. Otherwise the
        claim keeps no sender, and coverage_gap refuses it."""
        if "sender" not in allowed_ids or any(p.template_id == "sender" for p in out):
            return out
        if not (_QUOTED_MESSAGE.search(claim.text) or _SENDER_WORDS_RE.search(claim.text)):
            return out
        quote = self.the_quote(claim, out)
        writer = self.stated_sender(claim, quote) if quote else None
        party = {"person_ids": [writer]} if writer else self.received_from(claim, quote)
        if quote is None or party is None:
            return out
        params: dict[str, Any] = {"quoted_text": quote, **party}
        apps = self._message_apps(claim.text)
        if apps is None:
            return out  # a phone's messages, in a case that holds none
        # a phone's name names no app: "the SIGNAL PHONE" keeps code's sender (CodeRabbit)
        if not apps and _names_an_app_off_the_case(
            _unquoted(self._without_phone_names(_nfc(claim.text)))
        ):
            return out  # "the Signal message" on a case with no Signal (Codex on #169)
        if apps:  # the search stays on the apps named
            params["channels"] = apps
        phones = self._written_phones(_unquoted(_nfc(claim.text)))
        if len(phones) > 1:
            return out  # two phones: code never picks the one the message is on
        if phones:  # "On Item 1, PETROV wrote ...": the search stays on that phone (Codex)
            params["device_ids"] = sorted(phones)
        return [*out, Proposal("sender", params, code_made=True)]

    def _message_apps(self, claim_text: str) -> list[str] | None:
        """The apps a code-made sender searches: the apps the claim names other than a phone's
        ("told REYES on Telegram"), or, when it names only a phone's ("texted", "by iMessage"),
        every app in the case that holds a phone's messages, since "texted" may be SMS or
        iMessage (Codex on #164); None when the case holds no such app. Empty when the claim
        names no app."""
        # a phone's name names no app, kind or cue: "the WHATSAPP PHONE" no WhatsApp, "the SMS
        # PHONE" no SMS (CodeRabbit on #265)
        if self._phone_named_as_an_app(_nfc(claim_text)):
            return None  # "the SMS" for a phone: its name and the kind read the same
        unphoned = self._without_phone_names(_nfc(claim_text))
        # a handle is an account, never a kind or an app: "wrote to @sms" names no SMS, as
        # `claim_apps` reads it (Claude review on #265)
        words = _HANDLE_RE.sub(" ", _ADDRESS_RE.sub(" ", _unquoted(unphoned)))
        # "wrote on his second line" names no Line: a code-made row is never bound to a plain
        # word, as `_bind_named_app` binds none (CodeRabbit on #265)
        named = self._scope_apps(self._named_apps(unphoned), _HANDLE_RE.sub(" ", words))
        if (
            named
            and all(a.strip().casefold() in WIDER_APPS for a in named)
            and (services := self._service_scope(_HANDLE_RE.sub(" ", words)))
        ):
            # "sent an iMessage" names the service the case stores on the app that holds
            # iMessage and SMS together, not the whole app (`_service_scope`)
            return services
        if _PHONE_APP_WORD_RE.search(_HANDLE_RE.sub(" ", words)) and not named:
            # "PETROV wrote an SMS" ("on his second line" too, on a case with Line): the kinds
            # the words name, as `_claim_scope` binds them, never the iMessage store beside it,
            # which `_bind_named_app` would refuse (CodeRabbit on #265); None when the case
            # holds no app of those kinds
            return self._phone_apps_named(_HANDLE_RE.sub(" ", words)) or None
        if named:
            return named
        phone = [  # with an app that holds a phone's messages (iOS "Native Messages")
            app
            for app in self.channels()
            if app != CALL_CHANNEL
            and (namespace(app) == "tel" or app.strip().casefold() in WIDER_APPS)
        ]
        said = any(_has_word(words, w) for w in _PHONE_MESSAGE_WORDS) or any(
            _has_word(words, w) or _has_alias(words, w)
            for app in phone
            for w in (
                *CHANNEL_WORDS.get(app.casefold(), (app.casefold(),)),
                *APP_ALIASES.get(app.casefold(), ()),
            )
        )
        if not said:
            return []
        return phone or None

    def code_fills(
        self,
        claim: Claim,
        para: str,
        out: list[Proposal],
        allowed_ids: set[str],
        call_id: str | None,
    ) -> list[Proposal]:
        """Code's own fills after the model's items, in order: sender, time, caller, call count
        and meaning. The first pass and the testability step's repair both run exactly these
        (Codex on #169).

        Where code cannot read the claim's own words for a fill ("on the samsung" for the
        phone the expert named "the SAMSUNG": the words may be the phone or any Samsung), it
        keeps nothing for the claim and records why: the claim stays unproven, and the audit
        goes on (Codex on #211)."""
        if (tally := self._call_tally(claim, para, out, allowed_ids, call_id)) is not None:
            return tally
        if (
            none := self._no_contact_of_any_kind(claim, para, out, allowed_ids, call_id)
        ) is not None:
            return none
        out = self._saved_contact(claim, out, allowed_ids, call_id)
        try:
            out = self._shaped(claim, self._add_sender(claim, out, allowed_ids), call_id)
            out = self._shaped(claim, self._add_record_time(claim, para, out, allowed_ids), call_id)
            out = self._shaped(claim, self._add_recipient(claim, out), call_id)
            out = self._shaped(claim, self._add_caller(claim, out, allowed_ids), call_id)
            out = self._shaped(claim, self._person_s_number(claim, out, allowed_ids), call_id)
            out = self._shaped(claim, self._add_call_count(claim, out, allowed_ids), call_id)
            out = self._shaped(claim, self._bind_named_app(claim, out), call_id)
            out = self._add_meaning(claim, out, allowed_ids, call_id)
            out = self._add_unread_event(claim, out, allowed_ids, call_id)
            out = self._shaped(claim, self._tie_account_people(claim, out), call_id)
            out = self._texts_by_any_service(claim, out)
            return self._left_over(claim, out, allowed_ids, para)
        except Reject as e:
            self._drop(claim, None, f"code could not read the claim's own words: {e}", call_id)
            return []

    def _texts_by_any_service(self, claim: Claim, out: list[Proposal]) -> list[Proposal]:
        """A quoted message the claim calls a text ("texted", "a text message") on an app named
        for one service ("SMS", as AXIOM and Cellebrite name it), where the case stores another
        service's messages on that app: a text may be an SMS, an MMS, an iMessage or an RCS
        message, so the row reads the app beside all four (`channels.any_service`). A claim that
        writes a service ("an SMS", "an iMessage") keeps the app alone, and so does every claim
        of a case whose app holds only the service it is named for."""
        bare = self._service_bare(claim.text)
        text = _TEXT_MESSAGE_RE.search(bare) or _A_TEXT_RE.search(bare)
        if not text or _PHONE_APP_WORD_RE.search(bare):
            return out
        done: list[Proposal] = []
        for p in out:
            given = list(p.params.get("channels") or ()) if isinstance(p.params, dict) else []
            if (
                p.template_id in MESSAGE_TEXT_TEMPLATES
                and p.params.get("quoted_text")  # type: ignore[union-attr]
                and given
                and all(c.strip().lower() in SERVICE_CHANNELS for c in given)
                and not set(given) & SERVICE_CHANNELS
                and any(self._stored_services(c) - {c.strip().lower()} for c in given)
            ):
                p = replace(
                    p,
                    params={**p.params, "channels": [*given, *sorted(SERVICE_CHANNELS)]},
                    code_made=True,
                )
            done.append(p)
        return done

    def _person_s_number(
        self, claim: Claim, out: list[Proposal], allowed_ids: set[str]
    ) -> list[Proposal]:
        """A call's time range that names a person and, as a second party, the number the
        claim writes as that person's ("a call from SUBJECT-2's number, (919) 888-7386",
        "called SUBJECT-2 at (919) 888-7386") searches calls between the person's accounts and
        the number, which are one side of the call, so it finds none. The person is taken off
        the time range, which then times the call with the number, and the core identity row
        the claim keeps for the person and the number tests whose number it is. Only when the
        claim writes the person right before the number in one of those forms, the number is
        every account the time range names, and a core person_identity row names that person
        and those accounts; otherwise the rows stay as they were.

        These wordings give no caller row, so a core event row the checks never cover keeps
        the rest of what the claim says, who placed the call among it, for the expert: a call
        found with the number never carries the claim on its own (Claude review on #273). With
        no event template allowed, or a caller row already made, nothing changes."""
        if "event" not in allowed_ids or any(p.template_id == "caller" for p in out):
            return out
        ties = {
            (tuple(p.params.get("person_ids", [])), frozenset(p.params.get("account_ids", [])))
            for p in out
            if p.template_id == "person_identity" and p.is_core and isinstance(p.params, dict)
        }
        written = self._person_number_pairs(claim)
        if not ties or not written:
            return out
        fixed: list[Proposal] = []
        held: list[dict[str, Any]] = []  # each changed time range, as the model gave it
        for p in out:
            params = p.params
            if (
                p.template_id == "record_time"
                and isinstance(params, dict)
                and CALL_CHANNEL in params.get("channels", [])
                and not params.get("quoted_text")
                and params.get("account_ids")
                and not params.get("handles")
            ):
                accounts = frozenset(params["account_ids"])
                drop = {
                    pid
                    for pid in params.get("person_ids", [])
                    if ((pid,), accounts) in ties
                    and any(
                        who == pid
                        and all(_same_number(number, self.data.accounts[a]) for a in accounts)
                        for who, number in written
                    )
                }
                if len(drop) == 1:
                    held.append(dict(params))
                    kept = [x for x in params["person_ids"] if x not in drop]
                    params = {**params, "person_ids": kept}
                    p = Proposal(p.template_id, params, is_core=p.is_core, code_made=True)
            fixed.append(p)
        if len(held) != 1:
            # one call's time range only: an event row holds one call's window (Claude review
            # on #273)
            return out
        if not any(p.template_id == "event" and p.is_core for p in fixed):
            allowed = TEMPLATES["event"].allowed
            event = {k: v for k, v in held[0].items() if k in allowed}
            fixed.append(Proposal("event", event, is_core=True, code_made=True))
        return fixed

    def _person_number_pairs(self, claim: Claim) -> list[tuple[str, str]]:
        """(person id, number digits) for each place the claim writes a person right before a
        phone number as that person's: "SUBJECT-2's number, (919) 888-7386", "SUBJECT-2's cell
        phone number (919) 888-7386", "SUBJECT-2 at (919) 888-7386"."""
        try:
            skeleton, tokens = self._party_tokens(claim.text, NATIVE_CALL_APP)
        except Reject:
            return []
        out: list[tuple[str, str]] = []
        starts = sorted(tokens)
        for st, nxt in zip(starts, starts[1:], strict=False):
            kind, value = tokens[st]
            nkind, nvalue = tokens[nxt]
            if kind != "person" or nkind != "acct":
                continue
            end = skeleton.index("\x02", st) + 1
            if not _PERSON_S_NUMBER_RE.fullmatch(skeleton[end:nxt]):
                continue
            digits = phone_digits(nvalue)
            if digits is not None:
                out.append((value, digits))
        return out

    def _add_recipient(self, claim: Claim, out: list[Proposal]) -> list[Proposal]:
        """A message's time range that names its writer alone gets the one the claim writes it
        went to, from code, so the time check asks each record to involve both sides
        (involves_all): "On March 12, 2026, PETROV wrote to @northstar: ..." times PETROV's
        message to @northstar, not to anyone. Only for a claim whose checks alone can make it
        SUPPORTED, and only when the claim writes exactly one recipient code reads
        (`recipient_party`); otherwise the row stays as it was, and unbound_person leaves the
        claim unproven (Arsh, 2026-11-10)."""
        if claim.claim_type not in _CHECKED_TYPES:
            return out
        rows = [
            i
            for i, p in enumerate(out)
            if p.is_core
            and p.template_id == "record_time"
            and isinstance(p.params, dict)
            and _sides(p) <= 1
            and p.params.get("quoted_text")
        ]
        if not rows:
            return out
        party = self.recipient_party(claim, out)
        if party is None:
            return out
        # A time row naming no side takes the writer from the claim's one sender row on the
        # same words ("PETROV texted REYES 'its done' at 2:31 a.m.": the model timed the words
        # with no party).
        senders = [
            p.params
            for p in out
            if p.template_id == "sender" and p.is_core and isinstance(p.params, dict)
        ]
        writer = {
            k: list(v)
            for k, v in (senders[0] if len(senders) == 1 else {}).items()
            if k in PARTY_FIELDS and v
        }
        made = list(out)
        for i in rows:
            params = dict(made[i].params)
            if _sides(made[i]) == 0:
                if not writer or senders[0].get("quoted_text") != params.get("quoted_text"):
                    continue
                params |= writer
            if "person_ids" in party:
                if set(party["person_ids"]) & set(params.get("person_ids") or []):
                    continue  # the writer is no recipient of their own message
                params["person_ids"] = sorted(
                    {*(params.get("person_ids") or []), *party["person_ids"]}
                )
            elif params.get("account_ids") or params.get("handles"):
                continue  # accounts and handles are one side together (checks/_common.parties)
            else:
                params |= party
            made[i] = Proposal("record_time", params, is_core=True, code_made=True)
        return made

    def recipient_party(self, claim: Claim, out: list[Proposal]) -> dict[str, list[str]] | None:
        """The one party the claim writes a message went to, as time-check parameters, or
        None: a person the expert created whom every place the claim names is as the one
        written to ("wrote to REYES", "texted REYES", "instructed REYES"), or a handle written
        so ("wrote to @northstar"). A phone number or a second recipient gives None, and the
        claim stays unproven rather than timed against a guess."""
        text = _nfc(claim.text)
        bare, flat = _unquoted(text), _flat(text)
        quote = self.the_quote(claim, out)
        found: list[dict[str, list[str]]] = []
        try:
            spans = self._person_spans(bare)
        except Reject:
            return None
        for pid, places in spans.items():
            if places and all(
                only_addressed(text[s:e], claim.text, quote) or _TOLD_RE.search(flat[:s])
                for s, e in places
            ):
                found.append({"person_ids": [pid]})
        for m in _HANDLE_RE.finditer(bare):
            s, e = m.span()
            if (
                _TO_BEFORE_RE.search(bare[:s])
                or _ADDRESSED_RE.search(bare[:s])
                or _done_to(bare, s, e)
            ):
                found.append({"handles": [m.group(0)]})
        if self._numbers_named(bare) or any(
            phone_digits(m.group(0).strip(" .,-")) is not None for m in _PHONE_RE.finditer(bare)
        ):
            return None
        return found[0] if len(found) == 1 else None

    def _add_call_count(
        self, claim: Claim, out: list[Proposal], allowed_ids: set[str]
    ) -> list[Proposal]:
        """A claim that counts calls ("had five calls with (828) 520-5789") whose model answer
        gave one call's time range but no count gets the count from code: the same parties,
        phone and window, 'call' on the same app, and the one number of calls it states
        (validation fill f). The phone's side is its exact owner (`_count_calls`)."""
        if "message_count" not in allowed_ids or any(p.template_id == "message_count" for p in out):
            return out
        value = stated_call_count(self._count_words(claim.text))
        bare = _unquoted(_nfc(claim.text))
        if time_mentions(bare) and _ONE_CALL_RE.search(bare):
            # "two calls ..., including a call at about 9:00 p.m.": the time range dates one
            # call, not the count's own span (Codex on #169).
            return out
        times = [
            p
            for p in out
            if p.template_id == "record_time"
            and isinstance(p.params, dict)
            and CALL_CHANNEL in p.params.get("channels", [])
            and not p.params.get("quoted_text")
        ]
        if value is None or len(times) != 1:
            return out
        allowed = TEMPLATES["message_count"].allowed
        params = {k: v for k, v in dict(times[0].params).items() if k in allowed}
        params |= {
            "count_op": count_op(self._count_words(claim.text), value),
            "expected_count": value,
        }
        try:
            self._count_calls(claim, params)
        except Reject:
            return out  # the call's time stays tested; its count does not
        return [*out, Proposal("message_count", params, is_core=True, code_made=True)]

    def _call_tally(
        self,
        claim: Claim,
        para: str,
        out: list[Proposal],
        allowed_ids: set[str],
        call_id: str | None,
    ) -> list[Proposal] | None:
        """The rows for a count or absence claim that counts calls by who placed them or by
        kind, or says one side placed none, when the model's answer left no count or absence and
        the whole sentence is one plain form (`core/audit/call_tally.py`); None otherwise, and
        the claim is read as before. A count gives one row for all the calls and one for each
        part the words count ("two outgoing and one incoming"), with the side as called_by and
        the kind as call_kinds (contracts 0.10.0).

        The form is the whole claim, so the model's other rows are dropped but for a person's
        identity: they came with an answer that missed what the claim counts."""
        done = {"message_count", "no_contact"}
        if claim.claim_type not in (ClaimType.COUNT, ClaimType.ABSENCE):
            return None
        if any(p.template_id in done for p in out):
            return None
        try:
            rows = self._tally_rows(claim, para)
        except Reject as e:
            self._drop(claim, None, f"calls by side or kind: {e}", call_id)
            return None
        if not rows or not {p.template_id for p in rows} <= allowed_ids:
            return None
        made = self._shaped(claim, rows, call_id)
        if len(made) != len(rows):
            return None  # a part no row tests: the claim is not judged on the others
        return [*(p for p in out if p.template_id == "person_identity"), *made]

    def _no_contact_of_any_kind(
        self,
        claim: Claim,
        para: str,
        out: list[Proposal],
        allowed_ids: set[str],
        call_id: str | None,
    ) -> list[Proposal] | None:
        """The rows for an absence claim of any contact between a phone, or its one owner, and
        one other party, when the model's answer left no absence and the whole sentence is one
        plain form (`core/audit/no_contact.py`); None otherwise, and the claim is read as
        before. A core event no check reads stands beside the absence, so a record between the
        two sides contradicts the claim and finding none never supports it (overseer,
        2026-12-22: the pass side waits for policy P3)."""
        if claim.claim_type is not ClaimType.ABSENCE or not {"no_contact", "event"} <= allowed_ids:
            return None
        if any(p.template_id in {"message_count", "no_contact"} for p in out):
            return None
        try:
            row = self._no_contact_row(claim, para)
        except Reject as e:
            self._drop(claim, None, f"no contact of any kind: {e}", call_id)
            return None
        if row is None:
            return None
        made = self._shaped(claim, [row, self._unread_event([row])], call_id)
        if len(made) != 2:
            return None  # never the absence without the event that keeps it from a pass
        return [*(p for p in out if p.template_id == "person_identity"), *made]

    def _saved_contact(
        self, claim: Claim, out: list[Proposal], allowed_ids: set[str], call_id: str | None
    ) -> list[Proposal]:
        """An identity claim with nothing left of the model's answer that is wholly one plain
        sentence of `core/audit/saved_contact.py` gets one core contact_entry row for each number
        or address it writes, on the one phone it writes, with a core event no check reads
        where it says one entry holds several. Such claims are lost otherwise: a number that
        is only in the contact list is no account of the case. A contact found is for an
        examiner to accept; none found settles nothing."""
        if claim.claim_type is not ClaimType.IDENTITY or out:
            return out
        if not {"contact_entry", "event"} <= allowed_ids:
            return out
        text = _flat(_nfc(claim.text))
        bare = _unquoted(text)
        try:
            phones = self._phone_spans(bare)
        except Reject:
            return out
        quotes = [m for m in _QUOTE_SPAN_RE.finditer(text) if m.group(0)[1:-1].strip()]
        if len(phones) != 1 or len(quotes) != 1:
            return out
        idents: list[tuple[int, int]] = [m.span() for m in _MAIL_ADDRESS_RE.finditer(bare)]
        for m in _PHONE_RE.finditer(bare):
            words = m.group(0).strip(" .,-")
            if phone_digits(words) is not None:
                st = m.start() + m.group(0).index(words)
                idents.append((st, st + len(words)))
        held = {a.key for a in self.data.accounts.values()}
        if any(key("Phone", text[st:en]) in held for st, en in idents):
            return out  # an account of the case: the account's own row reads it
        marks = [
            (*phones[0][1:], saved_contact.PHONE),
            (*quotes[0].span(), saved_contact.NAME),
            *((st, en, saved_contact.IDENT) for st, en in idents),
        ]
        skeleton, at = "", 0
        for st, en, mark in sorted(marks):
            if st < at:
                return out  # two readings of the same words
            skeleton += text[at:st] + mark
            at = en
        form = saved_contact.read(skeleton + text[at:])
        if form is None:
            return out
        device = phones[0][0]
        name = quotes[0].group(0)[1:-1].strip()
        if (
            name.endswith((".", ","))
            and not self.conn.execute(
                "SELECT 1 FROM contacts WHERE trim(name) = ?", (name,)
            ).fetchone()
        ):
            name = name[:-1].rstrip()  # the claim's own punctuation, inside its closing mark
        made = [
            Proposal(
                "contact_entry",
                {"device_ids": [device], "quoted_text": name, "handles": [text[st:en]]},
                is_core=True,
                code_made=True,
            )
            for st, en in sorted(idents)
        ]
        if form.one_entry:
            made.append(self._unread_event(made))
        kept = self._shaped(claim, made, call_id)
        return kept if len(kept) == len(made) else out

    def _no_contact_row(self, claim: Claim, para: str) -> Proposal | None:
        """The absence row of `_no_contact_of_any_kind`; None when the sentence is not one of
        the forms. Raises Reject where it is one but a side, the app or the time is not plain."""
        text = _flat(_nfc(claim.text))
        try:
            named = self._named_apps(claim.text)
            app = named[0] if len(named) == 1 else NATIVE_CALL_APP
            skeleton, tokens = self._party_tokens(claim.text, app)
        except Reject:
            return None
        form = no_contact.read(skeleton)
        if form is None:
            return None
        if tokens[form.b][0] == "phone":
            raise Reject("the two sides are not a phone or its owner and one other")
        if form.app is not None and not (len(named) == 1 and self._is_app_name(form.app, app)):
            raise Reject("the word before the contact is not one app the case holds")
        phone, owner = self._tally_phone(tokens[form.a], None)
        party = text[form.b : skeleton.index("\x02", form.b) + 1]
        if _unquoted(party) != party:
            # 'no Skype communication between SUBJECT-1 and "Kay R"': a display name, which
            # must be one account on the one app the claim names
            if form.app is None or self._person_named(party.strip('"\u201c\u201d ,')) is not None:
                raise Reject("a display name is read only on the app the claim names")
            keys = self._tally_keys(party, app, phone, claim.text)
            if len(keys) != 1:
                raise Reject(f"{party} is not one account on {app}")
            accounts = sorted(self.data.account_ids(keys))
            params: dict[str, Any] = {
                "person_ids": [owner],
                "account_ids": accounts,
                "channels": [app],
            }
            devices = [phone]
        else:
            # The same sentence in the one wording the absence's sides are read from.
            on = f"by {form.app} " if form.app is not None else ""
            plain = claim.model_copy(
                update={"text": f"There was no contact {on}between {phone} and {party}."}
            )
            params = {}
            devices = self._absence_parties(plain, params, [phone], para)
        lead, tail = (text[a:b] for a, b in form.plain)
        said = [x for x in (lead, tail) if x.strip(" ,")]
        whole = no_contact.whole_period(said[0]) if len(said) == 1 else None
        if whole is not None:
            start, end, raw = whole
            window = self._zoned_window(
                None, start, end, devices, raw, text=claim.text, said_in=claim.paragraph_id
            )
        else:
            for w in _words(f"{lead} {tail}").split():
                if not (w in _PREFIX_WORDS or w in _MONTHS or w in _WEEKDAYS or w.isdigit()):
                    raise Reject(f"{_as_written(claim.text, w)!r} is no part of a date")
            if not one_absence_period(f"{lead} ; {tail}"):  # not a phone's "SECOND PHONE"
                raise Reject("the claim writes more than one day or period")  # "March 7 and 14"
            window = self._stated(claim, para, devices, "no_contact", None)
        params |= {"device_ids": devices, "window": window}
        return Proposal("no_contact", params, is_core=True, code_made=True)

    def _tally_rows(self, claim: Claim, para: str) -> list[Proposal]:
        """The rows of `_call_tally`; none when the sentence is not one of the forms. Raises
        Reject where it is one but a side, the app or the time is not plainly one."""
        text = _flat(_nfc(claim.text))
        try:
            # the party tokens do not hang on the app, but for an account's bare identifier,
            # which is a party only on the app the claim names
            named = self._named_apps(claim.text)
            app = named[0] if len(named) == 1 else NATIVE_CALL_APP
            skeleton, tokens = self._party_tokens(claim.text, app)
        except Reject:
            return []
        form = call_tally.read(skeleton, _number)
        if form is None or not form.placed_by and not form.parts and not form.kind:
            return []
        for start, end in form.plain:
            for w in _words(text[start:end]).split():
                if not (w in _PREFIX_WORDS or w in _MONTHS or w in _WEEKDAYS or w.isdigit()):
                    raise Reject(f"{_as_written(claim.text, w)!r} is no part of a date")

        if not one_absence_period(" ; ".join(text[start:end] for start, end in form.plain)):
            # "June 1 and June 4" is no range: June 2 and 3 are not the claim's days
            raise Reject("the claim writes more than one day or period")

        def words(start: int) -> str:
            return text[start : skeleton.index("\x02", start) + 1]

        a, b = tokens[form.a], tokens[form.b]
        if b[0] == "phone" or (form.same_as_a is not None and tokens[form.same_as_a] != a):
            raise Reject("the two sides of the calls are not a phone or person and one other")
        phone, owner = self._tally_phone(a, None if form.via is None else tokens[form.via])
        # The same sentence with nothing said of side or kind, which code reads as it reads any
        # count of calls or absence of them: one party each side, on the one app it names.
        lead = text[: form.a]
        who, party = words(form.a), words(form.b)
        if form.n is None:
            if form.b_id is not None or form.apps:
                raise Reject("an absence by side is read on calls of every app only")
            on = who if a[0] == "phone" else words(form.via) if form.via is not None else phone
            plain = claim.model_copy(update={"text": f"{lead}{on} had no calls with {party}."})
            params: dict[str, Any] = {}
            devices = self._absence_parties(plain, params, [phone], para)
            template_id = "no_contact"
        else:
            said = f"{form.apps[0]} " if form.apps else ""
            plain = claim.model_copy(
                update={"text": f"{lead}{who} had {form.n} {said}calls with {party}."}
            )
            params, devices = {"device_ids": [phone]}, [phone]
            self._count_calls(plain, params)
            (app,) = [c for c in params["channels"] if c != CALL_CHANNEL]
            if not all(self._is_app_name(x, app) for x in form.apps):
                raise Reject("the words before the calls are not the one app they were on")
            if form.b_id is not None:
                name, ident = (
                    self._tally_keys(words(x), app, phone, plain.text) for x in (form.b, form.b_id)
                )
                if name != ident:
                    raise Reject("the name and the id beside it are not one account")
            template_id = "message_count"
        people, accounts = params.get("person_ids", []), params.get("account_ids", [])
        if owner not in people or len(people) + bool(accounts) != 2:
            raise Reject("the two sides of the calls are not both plain")
        other = [p for p in people if p != owner] or accounts
        sides = {"a": [owner], "b": other}
        params |= {
            "device_ids": devices,
            "window": self._stated(claim, para, devices, template_id, None),
        }
        if form.kind:
            params["call_kinds"] = [form.kind]
        if form.placed_by:
            params["called_by"] = sides[form.placed_by]
        if form.n is not None:
            params |= {"count_op": "eq", "expected_count": form.n}
        rows = [params]
        for part in form.parts:
            side = part.placed_by
            if isinstance(side, int):
                side = {a: "a", b: "b"}.get(tokens[side])
                if side is None:
                    raise Reject("the claim says a third party placed some of the calls")
            elif side is not None and a[0] != "phone":
                raise Reject("incoming and outgoing are read from a phone, and none is written")
            row = params | {"expected_count": part.n}
            if side is not None:
                row["called_by"] = sides[side]
            if part.kind is not None:
                row["call_kinds"] = [part.kind]
                if part.app is not None and not self._is_app_name(part.app, app):
                    raise Reject("the claim counts calls on two apps together")
            rows.append(row)
        return [Proposal(template_id, r, is_core=True, code_made=True) for r in rows]

    def _tally_phone(self, first: tuple[str, str], via: tuple[str, str] | None) -> tuple[str, str]:
        """(the phone whose records are read, its exact owner by confirmed stipulation): the
        phone the sentence writes as its first side, or, for a person, the phone it writes the
        calls were made from, else the case's only phone. Raises Reject when the sentence's
        first side is not that phone or its owner."""
        if via is not None and (via[0] != "phone" or first[0] == "phone"):
            raise Reject("the claim writes the calls were made from something but one phone")
        if first[0] == "phone":
            phone = first[1]
        elif via is not None:
            phone = via[1]
        else:
            phones = [d for (d,) in self.conn.execute("SELECT id FROM devices")]
            if len(phones) != 1:
                raise Reject("the claim writes no phone, and the case holds more than one")
            (phone,) = phones
        owner = self._phone_owner(phone)
        if owner is None or first[0] == "person" and first[1] != owner or first[0] == "acct":
            raise Reject("the first side of the calls is not the phone or its one owner")
        return phone, owner

    def _tally_keys(self, written: str, app: str, phone: str, claim_text: str) -> set[Key]:
        """The account keys a name or an id written for one side is on the calls' app."""
        acc = _Account(as_written=written.strip().strip('"\u201c\u201d').strip(" ,"), app=app)
        try:
            found = self._accounts(acc, [phone], claim_text)
        except Reject:
            found = self._accounts_named(acc, [phone], claim_text)
        return {self.data.accounts[a].key for a in found}

    def claim_apps(self, claim_text: str) -> frozenset[str]:
        """The apps, casefolded, that `_bind_named_app` gives a message row the model left on no
        app: those the claim names, else for a text message the case's apps of a phone's own
        messages. Empty when the claim names none. The sheet check does not count them against
        a sheet that names no app (core/audit/testability.py), as they are the claim's own."""
        claim_text = self._without_phone_names(_nfc(claim_text))
        # a handle ("to @sms") names an account, not an app (CodeRabbit on #265)
        bare = _HANDLE_RE.sub(" ", _ADDRESS_RE.sub(" ", _unquoted(claim_text)))
        apps = self._scope_apps(self._named_apps(claim_text), bare)
        if not apps and _PHONE_APP_WORD_RE.search(bare):
            # "sent an iMessage": the kinds the words name, as `_bind_named_app` binds them
            apps = self._phone_apps_named(bare)
        elif not apps and (_TEXT_MESSAGE_RE.search(bare) or _IMESSAGE_RE.search(bare)):
            apps = self._phone_message_apps()
        elif apps and _PHONE_APP_WORD_RE.search(bare):
            # "on Telegram or SMS": the phone apps the word names are the claim's too, as
            # `_bind_named_app` binds them (CodeRabbit on #265)
            apps = [*apps, *self._phone_apps_named(bare)]
        return frozenset(a.casefold() for a in apps)

    def _scope_apps(self, apps: list[str], bare: str) -> list[str]:
        """The named apps a message row is bound to, less each plain-word app the claim does
        not write as a name: "wrote to REYES on his second line" names no Line, so every app is
        searched, or a phone's own messages for "texted", and "Telegram or his line" binds
        Telegram alone. `claim_apps` and `_message_apps` read the same, so code never binds a
        row to a plain word and the sheet check never excuses an app the claim's words do not
        name (CodeRabbit on #265)."""
        return [
            a
            for a in apps
            if a.casefold() not in _PLAIN_WORD_APPS or self._written_as_name(bare, a)
        ]

    def _phone_apps_named(self, bare: str) -> list[str]:
        """The case's apps of a phone's own messages that the words name by kind ("SMS",
        "MMS", "RCS", "iMessage"), each kind apart, and an app that holds several kinds
        ("Native Messages", WIDER_APPS), where the expert-only event then reads which kind a
        row was (`_add_unread_event`). Such an app is read as the services the words name
        instead ("imessage"), when the case stores them there (`_service_scope`)."""
        kinds = {_phone_kind(w) for w in _PHONE_APP_WORD_RE.findall(bare)}
        services = self._service_scope(bare)
        out: list[str] = []
        for a in self._phone_message_apps():
            if a.strip().casefold() in WIDER_APPS:
                out += services or [a]
            elif _phone_kind(a.strip()) in kinds:
                out.append(a)
        return list(dict.fromkeys(out))

    def _stored_services(self, app: str) -> frozenset[str]:
        """The services the case stores for messages on the app (contracts and schema 0.10.0,
        message_services); none in a case made before that table."""
        if app not in self._services_on:
            if self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'message_services'"
            ).fetchone():
                rows = self.conn.execute(
                    "SELECT DISTINCT s.service FROM message_services s JOIN messages m"
                    " ON m.id = s.message_id JOIN threads t ON t.id = m.thread_id"
                    " WHERE t.app = ?",
                    (app,),
                )
                self._services_on[app] = frozenset(r[0] for r in rows)
            else:
                self._services_on[app] = frozenset()
        return self._services_on[app]

    def _service_scope(self, bare: str) -> list[str] | None:
        """The services ("imessage", "sms") a claim's words name, which its rows on an app that
        holds several (iOS "Native Messages", WIDER_APPS) read instead of the whole app: only
        when every word it writes for a phone's own messages names one of `_SERVICE_KINDS`
        ("sent an iMessage", "an SMS"; never "texted" or "a text message", which may be
        either), no other word for that app is written, and the case stores each service on
        every such app (contracts and schema 0.10.0). A message whose service the source did not
        give is then never taken as found, and holds a count or an absence open
        (core/audit/checks/_common.py, `channel_maybe`). None otherwise: the app's own reading
        stands (an expert-only event, or no count or absence). `bare` is the claim with its
        quotes, handles, addresses and phone names blanked."""
        kinds = {_phone_kind(w) for w in _PHONE_APP_WORD_RE.findall(bare)}
        if not kinds or not kinds <= _SERVICE_KINDS:
            return None
        if any(_phone_kind(m.group(0)) not in kinds for m in _TEXT_MESSAGE_RE.finditer(bare)):
            return None  # "texted", "a text message": either service
        wider = [a for a in self._phone_message_apps() if a.strip().casefold() in WIDER_APPS]
        if not wider:
            return None
        for app in wider:
            said = [
                w
                for w in APP_ALIASES.get(app.strip().casefold(), ())
                if _has_alias(bare, w) and _phone_kind(w) not in kinds
            ]
            if said or not kinds <= self._stored_services(app):
                return None
        return sorted(kinds)

    def _service_bare(self, claim_text: str) -> str:
        """The claim as `_service_scope` reads it."""
        text = self._without_phone_names(_nfc(claim_text))
        return _HANDLE_RE.sub(" ", _ADDRESS_RE.sub(" ", _unquoted(text)))

    def _as_services(self, claim_text: str, channels: Iterable[str]) -> list[str] | None:
        """The channels with each app that holds several kinds of a phone's own messages
        replaced by the services the claim names (`_service_scope`); None when no app is
        replaced."""
        given = [str(c) for c in channels]
        if not any(c.strip().casefold() in WIDER_APPS for c in given):
            return None
        services = self._service_scope(self._service_bare(claim_text))
        if not services:
            return None
        return list(
            dict.fromkeys(
                x for c in given for x in (services if c.strip().casefold() in WIDER_APPS else [c])
            )
        )

    def _phone_kinds_lacking(self, bare: str) -> list[str]:
        """The kinds of a phone's own messages the words name ("SMS or MMS") that no case app
        holds: read on the kinds it does hold, the alternative goes unsearched, and a copy
        outside the range on the other could fail a true claim (CodeRabbit on #265). Empty
        when an app holds several kinds (WIDER_APPS), as `_phone_apps_named` reads it."""
        apps = self._phone_message_apps()
        if any(a.strip().casefold() in WIDER_APPS for a in apps):
            return []
        held = {_phone_kind(a.strip()) for a in apps}
        kinds = dict.fromkeys(_phone_kind(w) for w in _PHONE_APP_WORD_RE.findall(bare))
        return [k for k in kinds if k not in held]

    def _without_phone_names(self, text: str) -> str:
        """The text with each phone's name the expert gave written as spaces: "the WHATSAPP
        PHONE" says nothing of WhatsApp."""
        try:
            spans = self._phone_spans(text)
        except Reject:
            return text  # a phone's name in lower case: its words stay, and may name an app
        return _blank(text, [(st, en) for _, st, en in spans])

    def _phone_named_as_an_app(self, text: str) -> bool:
        """True when the claim, outside its quotes, writes a phone by a name that is only an
        app's or a kind's ("the SMS", "the SIGNAL", whether or not the case holds Signal):
        where the claim writes that word, code cannot tell the phone from the app, so no
        message row is kept (CodeRabbit on #265). A longer name ("the SMS SIGNAL PHONE") is
        a phone's name only."""

        # quotes are blanked in place, so each span still reads the claim's own words; a name
        # only inside a handle ("to @SMS") or a web address is skipped by `_phone_spans`
        # itself, which keeps one written just before an address ("SMS,https://x.com")
        try:
            spans = self._phone_spans(_unquoted(text))
        except Reject:
            return False  # a phone's name in lower case: its words stay, as before
        for _, st, en in spans:
            bare = re.sub(r"(?i)^the\s+", "", text[st:en]).strip()
            if any(
                rx.fullmatch(bare)
                for rx in (
                    _PHONE_APP_WORD_RE,
                    _OTHER_CALL_APPS_RE,
                    _OTHER_CALL_APPS_CAP_RE,
                    _OTHER_MESSAGE_APPS_RE,
                    _OTHER_MESSAGE_APPS_CAP_RE,
                )
            ) or any(
                (a, b) == (0, len(bare))
                for app in self._named_apps(bare)
                for a, b in self._app_mentions(bare, app)
            ):
                return True
        return False

    def _apps_named_together(self, claim_text: str) -> list[str]:
        """The words naming the claim's apps, as one phrase, when it names two or more and
        any two named next to each other are not joined by "or" alone ("on Telegram and
        Viber", "on Telegram and on either Viber or WhatsApp", "Telegram, Viber or WhatsApp",
        "on Telegram and SMS"); empty for one app, or when every join is an "or" ("on
        Telegram or Viber", "Telegram or Wickr" for Wickr Pro). An app is found by its name
        or a short name (APP_ALIASES), and a phone's own messages app by the word that names
        it ("SMS", "iMessage"), never by "texted". An app whose name the words do not write
        is read as joined (CodeRabbit on #265)."""
        text = self._without_phone_names(_nfc(claim_text))
        apps = self._named_apps(text)
        bare = _HANDLE_RE.sub(" ", _ADDRESS_RE.sub(" ", _unquoted(text)))
        found: list[tuple[int, int, str]] = []
        missing: list[str] = []
        for app in apps:
            # the same matcher as binding: "Line-Business" is Line Business (CodeRabbit on #265)
            mine = [(st, en, app) for st, en in self._app_mentions(bare, app)]
            if not mine:
                missing.append(app)
            found += mine
        # Each mention is read as the longest name written there: "Facebook Messenger" is one
        # app, not Facebook beside it; "Facebook and Facebook Messenger" keeps both
        # (CodeRabbit on #265).
        spans: list[tuple[int, int, str]] = []
        for st, en, app in sorted(found, key=lambda s: (s[0], s[0] - s[1])):
            if not any(a <= st and en <= b for a, b, _ in spans):
                spans.append((st, en, app))
        for m in _PHONE_APP_WORD_RE.finditer(bare):
            if not any(st < m.end() and m.start() < en for st, en, _ in spans):
                # "SMS and MMS" are two kinds, as `_phone_apps_named` reads them (CodeRabbit
                # on #265)
                spans.append((*m.span(), _phone_kind(m.group(0))))
        if len({a for *_, a in spans} | set(missing)) < 2:
            return []
        spans.sort()
        if missing:
            return [" and ".join(dict.fromkeys(a for *_, a in spans))]
        together = False
        for (_, end, a), (start, _, b) in zip(spans, spans[1:], strict=False):
            if a == b:
                continue
            gap = bare[end:start]
            # "/" keeps two apps alternatives only alone between them ("Telegram/Viber"), never
            # inside a date in the gap (CodeRabbit on #265)
            alone = (
                re.search(r"(?i)\bor\b", gap) or re.fullmatch(r"\s*/\s*", gap)
            ) and not re.search(r"(?i)\b(?:and|both|plus|as\s+well\s+as|also)\b|&", gap)
            together = together or not alone
        if not together:
            return []
        return [" ".join(bare[spans[0][0] : spans[-1][1]].split())]

    def _bind_named_app(self, claim: Claim, out: list[Proposal]) -> list[Proposal]:
        """A message row searched on no app (channels empty) in a claim that names its app
        gets that app from code, so the checks never find the words or the parties on an app
        the claim does not name: "SUBJECT-1 wrote to SUBJECT-2 on Viber" is never SUPPORTED on
        a WhatsApp message, and "no contact on Signal" or "did not text" is never CONTRADICTED
        by WhatsApp messages (v5 failure hunt, 2026-11-16). The row gets the one app the claim
        names, or the apps it names when several ("texted REYES on Telegram" is Telegram); a
        text message on no named app ("texted", "an SMS", "iMessage") gets the case's one app
        of a phone's own messages. Raises Reject, so the claim stays unproven, when the claim
        names an app the case does not hold, an email, or a text message the case has no
        single app for; for a count or an absence on an app that holds more than the words
        name (iOS "Native Messages"); for an absence that names one kind of contact ("never
        messaged", "by telephone"), whatever its app; and for a count or an absence on an app
        whose name the claim writes only as a plain word ("his second line"). Calls keep
        `_call_app`'s reading."""
        app_rows = [
            i
            for i, p in enumerate(out)
            if p.is_core and isinstance(p.params, Mapping) and p.template_id in _APP_ROW_TEMPLATES
        ]
        if not app_rows:
            return out
        # a record_time with no quote is a call's time, which `_call_app` reads; every other
        # row here reads messages (sender, a quoted record_time, a count, an absence)
        reads_messages = any(
            out[i].template_id != "record_time" or out[i].params.get("quoted_text")
            for i in app_rows
        )
        if reads_messages and self._phone_named_as_an_app(_nfc(claim.text)):
            # "on the SMS, PETROV sent an SMS" or "never texted on the SMS" for a phone named
            # "the SMS": no row can tell the phone from the kind, so the claim stays unproven
            # (CodeRabbit on #265)
            raise Reject("the claim writes a phone by a name that is only an app's or a kind's")
        # "the TELEGRAM PHONE" names a phone, not an app (`_absence_parties`; CodeRabbit on
        # #265)
        text = self._without_phone_names(_nfc(claim.text))
        # a handle ("to @sms") names an account, not an app (CodeRabbit on #265)
        bare = _HANDLE_RE.sub(" ", _ADDRESS_RE.sub(" ", _unquoted(text)))
        apps = self._named_apps(text)
        # "sent an iMessage" on an app that holds iMessage and SMS together: a row the model or
        # code put on that app reads the iMessage service instead, when the case stores it
        # (`_service_scope`, contracts 0.10.0)
        for i in app_rows:
            p = out[i]
            if (swap := self._as_services(claim.text, p.params.get("channels") or ())) is not None:
                out[i] = Proposal(
                    p.template_id, {**p.params, "channels": swap}, is_core=p.is_core,
                    code_made=True, unread=p.unread,
                )  # fmt: skip
        if self._service_scope(bare):
            # the word that names the app ("iMessage" for "Native Messages") names its service
            # here, which the kinds below bind; the app itself is no app the claim names
            apps = [a for a in apps if a.strip().casefold() not in WIDER_APPS]

        def plain_word(app: str) -> bool:
            # "his second line": a plain word that may name no app at all
            # written with a capital is a name, however the export spells the app ("Recents"
            # for an export's "recents"; CodeRabbit on #265); the one rule `_scope_apps` holds
            return not self._scope_apps([app], bare)

        # "by phone" is read before a phone named "Phone" is blanked; the message and call
        # words after, so a phone named "Messages Phone" is no kind of contact (CodeRabbit on
        # #265)
        with_names = _ADDRESS_RE.sub(" ", _unquoted(_nfc(claim.text)))
        # A kind written only inside quotes ('no "calls" with REYES') is still the claim's one
        # kind (CodeRabbit on #287); handles and addresses are no kind words.
        quoted_too = _HANDLE_RE.sub(" ", _ADDRESS_RE.sub(" ", text))
        one_kind = bool(
            _MESSAGE_WORD_RE.search(quoted_too)
            or _CALL_WORD_RE.search(quoted_too)
            or _BY_PHONE_RE.search(with_names)
        )
        # Guards on every count and absence row, whether code or the model chose its apps
        # (Greptile on #265).
        for i in app_rows:
            p = out[i]
            if p.template_id not in WHOLE_APP_TEMPLATES:
                continue
            calls_only = [c.casefold() for c in p.params.get("channels") or ()] == [CALL_CHANNEL]
            if (
                p.template_id == "no_contact"
                and one_kind
                and not (calls_only and calls_alone(claim.text))
            ):
                # "SUBJECT-1 did not message SUBJECT-2", "never messaged on Telegram", "no
                # contact by telephone": one kind of contact, and the absence check reads
                # messages and calls alike on every app it searches
                raise Reject(
                    "the claim names one kind of contact, and the absence check reads every kind"
                )
            if p.template_id == "no_contact" and set(p.params.get("channels") or ()) & (
                SERVICE_CHANNELS
            ):
                self._service_absence_plain(claim, p)
            chosen = list(p.params.get("channels") or ()) or apps
            if bad := [a for a in chosen if plain_word(a)]:
                shown = _as_written(claim.text, bad[0])
                raise Reject(
                    f"the claim's {shown!r} may be a plain word, not the app, so no count or"
                    " absence is read on it"
                )
            # "exactly 2 messages on Telegram and Viber" is never counted on Telegram alone
            # (CodeRabbit on #265)
            given = {c.casefold() for c in p.params.get("channels") or ()}
            if given and (left := [a for a in apps if a.casefold() not in given]):
                raise Reject(
                    f"the claim names {left[0]!r}, which the count or absence does not read"
                )
        # An app or email the case does not hold, beside one it holds or alone, whether code or
        # the model chose the rows' apps: "on Telegram and Signal" on a case with no Signal is
        # never read on Telegram alone, nor "on Signal" on the model's Telegram (CodeRabbit on
        # #265).
        if self._names_an_app_the_case_lacks(bare) or _EMAIL_RE.search(bare):
            raise Reject(
                "the claim names an app no assumption of it searches"
                if not apps
                else "the claim also names an app no assumption of it searches"
            )
        texty = bool(_TEXT_MESSAGE_RE.search(bare) or _IMESSAGE_RE.search(bare))
        if texty and not apps:
            # A count or an absence of text messages, on rows the model scoped too: it reads
            # one app, so it is refused when the case holds several apps of a phone's own
            # messages ("2 text messages" counted on SMS alone beside iMessage; CodeRabbit on
            # #265). An app the claim does not name is refused when the row is read.
            phone_apps = self._phone_message_apps()
            if len(phone_apps) > 1 and any(
                out[i].template_id in WHOLE_APP_TEMPLATES for i in app_rows
            ):
                raise Reject(
                    f"the claim names a text message and the case holds {len(phone_apps)} apps"
                    " of a phone's own messages, so no count or absence is read on one"
                )
        phone_named: list[str] = []
        if apps and _PHONE_APP_WORD_RE.search(bare):
            # "on Telegram or SMS": a phone's own messages app written by name beside another
            # app, which `_named_apps` leaves out. Its rows search the phone apps that word
            # names too, and no count or absence reads the mix (CodeRabbit on #265).
            phone_named = self._phone_apps_named(bare)
            if not phone_named or self._phone_kinds_lacking(bare):
                raise Reject("the claim also names a phone's own messages app the case lacks")
            if any(out[i].template_id in WHOLE_APP_TEMPLATES for i in app_rows):
                raise Reject(
                    "the claim names a phone's own messages app beside another app, so no"
                    " count or absence is read"
                )
        kinds_named = bool(_PHONE_APP_WORD_RE.search(bare))
        if kinds_named:
            # "sent an iMessage": a row on a phone's own messages app the words do not name
            # ("SMS"), whether code or the model chose it, may pass on a message of another
            # kind (CodeRabbit on #265)
            named_kinds = {a.casefold() for a in self._phone_apps_named(bare)}
            phone_apps = {a.casefold() for a in self._phone_message_apps()}
            lacking = self._phone_kinds_lacking(bare)
            for i in app_rows:
                for c in out[i].params.get("channels") or ():
                    if c.casefold() in phone_apps and c.casefold() not in named_kinds:
                        raise Reject(f"the claim names a kind of text message {c!r} does not hold")
                    if c.casefold() in phone_apps and lacking:
                        # "on SMS or MMS" with no MMS app: the SMS alone is not the claim's
                        # every alternative (CodeRabbit on #265)
                        raise Reject(
                            f"the claim names a kind of text message ({lacking[0]}) the case"
                            " holds no app for"
                        )

        # Rows on no app, and message rows the model put on fewer apps than the claim names:
        # "Telegram or SMS" read on Telegram alone misses an SMS in the range, and a Telegram
        # copy outside it would then fail the time check of a true claim (CodeRabbit on #265).
        # A count or an absence on fewer apps is refused above.
        # the claim names several apps as alternatives, its own words, not code's spread
        alternatives = (
            len(
                {
                    a.casefold()
                    for a in [*apps, *(self._phone_apps_named(bare) if kinds_named else [])]
                }
            )
            > 1
        )

        def _parties_reach(rows_out: list[Proposal]) -> list[Proposal]:
            # "Telegram or SMS" with a party the model put on accounts: an account holds one
            # app's messages, so a row on several apps may search one of them for no one, and a
            # copy outside the range on the other could fail a true claim (CodeRabbit on #265).
            # A party given as a person is read on every app. Whether code or the model put the
            # row on several apps.
            for i in app_rows:
                p = rows_out[i]
                chans = {str(c).strip().casefold() for c in p.params.get("channels") or ()}
                if (
                    len(chans) > 1
                    and CALL_CHANNEL not in chans
                    and (p.params.get("account_ids") or (p.params.get("handles") and alternatives))
                ):
                    # A handle on several apps resolves to one account, on one app (`parties`),
                    # so "@northstar on Telegram or SMS" reads one of them (CodeRabbit on #265).
                    # "texted @northstar", spread by code over the phone's own apps, names no
                    # app: the handle reads the one its account is on, as it would on one app.
                    raise Reject(
                        "a party is given as accounts or a handle, which do not reach every"
                        " app the row searches"
                    )
            return rows_out

        unscoped = [i for i in app_rows if not out[i].params.get("channels")]
        try:
            found = self._claim_scope(
                self._scope_apps(apps, bare), phone_named, kinds_named, texty, bare
            )
        except Reject:
            if unscoped:
                raise
            return _parties_reach(out)
        if not found:
            return _parties_reach(out)  # the claim names no app: every app is searched

        # A row the model scoped is widened by every app the claim names ("Telegram or
        # viber"; CodeRabbit on #265), but never by a plain word that may name none ("his
        # accounts", "a regular line") unless written as a name, and a call keeps
        # `_call_app`'s reading.
        wide = self._scope_apps(found, bare)
        # The claim names its apps itself ("texted REYES on Telegram"): a row the model put on
        # more apps keeps only those, so an SMS record never passes for a claim on Telegram
        # alone. With no app named, "texted" keeps the model's apps beside the phone's own
        # (CodeRabbit on #265).
        explicit = {a.casefold() for a in wide} if self._scope_apps(apps, bare) else set()

        def short(i: int) -> bool:
            p = out[i]
            given = {str(c).strip().casefold() for c in p.params.get("channels") or ()}
            # a call keeps `_call_app`'s reading, also with no app given: "called REYES and
            # then texted him" never moves the call's time onto SMS (Claude review on #265)
            if CALL_CHANNEL in given or (
                p.template_id == "record_time" and not p.params.get("quoted_text")
            ):
                return False
            if not given:
                return True
            if explicit and given - explicit:
                return True
            return p.template_id not in WHOLE_APP_TEMPLATES and any(
                a.casefold() not in given for a in wide
            )

        rows = [i for i in app_rows if short(i)]
        if not rows:
            return _parties_reach(out)
        made = list(out)
        for i in rows:
            p = out[i]
            if p.template_id in WHOLE_APP_TEMPLATES and any(
                a.casefold() in WIDER_APPS for a in found
            ):
                raise Reject(
                    f"{found[0]!r} holds more than the claim's words name, so no count or"
                    " absence is read on it"
                )
            given = [str(c) for c in p.params.get("channels") or ()]
            if explicit and {g.strip().casefold() for g in given} - explicit:
                if p.template_id in WHOLE_APP_TEMPLATES:
                    # "3 messages on Telegram" counted on Telegram and SMS would count SMS
                    raise Reject(
                        "a count or absence searches an app the claim does not name, so it is"
                        " not read"
                    )
                given = [g for g in given if g.strip().casefold() in explicit]
            scope = list(dict.fromkeys([*wide, *given])) if given else list(found)
            made[i] = Proposal(
                p.template_id, {**p.params, "channels": scope}, is_core=True, code_made=True
            )
            if p.template_id == "no_contact" and set(scope) & SERVICE_CHANNELS:
                # a row with no app that code puts on the service ("no iMessages with X")
                self._service_absence_plain(claim, made[i])
        return _parties_reach(made)

    def _claim_scope(
        self, apps: list[str], phone_named: list[str], kinds_named: bool, texty: bool, bare: str
    ) -> list[str]:
        """The apps `_bind_named_app` gives the claim's message rows: those it names, else the
        kinds of a phone's own messages it names, else for a text message every app of a
        phone's own messages; empty when it names none. Raises Reject when it names a kind
        the case has no app for."""
        if apps:
            # "texted REYES on Telegram": the app the claim names
            return list(dict.fromkeys([*apps, *phone_named]))
        if kinds_named:
            # "sent an iMessage", "an SMS": the apps of the kinds the words name, never an SMS
            # app for an iMessage (CodeRabbit on #265)
            found = self._phone_apps_named(bare)
            if not found or self._phone_kinds_lacking(bare):
                raise Reject("the claim names a phone's own messages app the case lacks")
            return found
        if texty:
            # every app of a phone's own messages, as for a code-made sender ("texted" may be
            # SMS or iMessage; `_message_apps`, Codex on #164); a count or an absence reads one
            # app only (Claude review on #265)
            found = self._phone_message_apps()
            if not found:
                raise Reject("the claim names a text message and the case holds no such app")
            return found
        return []  # the claim names no app: every app is searched, as it says

    def _add_unread_event(
        self, claim: Claim, out: list[Proposal], allowed_ids: set[str], call_id: str | None
    ) -> list[Proposal]:
        """A claim whose checks alone could make it SUPPORTED, and whose words state more than
        those checks read (`unread_words`: "SUBJECT-2 read it at 9:21 a.m.", "sent a photo",
        "the first message that day", "while driving"), gets a core event assumption from
        code beside its checks. The event has no check, so only an expert's acceptance covers
        it, and the claim is never SUPPORTED on its checks alone (v5 failure hunt,
        2026-11-16), as with a missed call (`_add_caller`). Raises Reject, so the claim stays
        unproven, when the event template is not allowed for it."""
        if claim.claim_type not in _CHECKED_TYPES or not any(p.is_core for p in out):
            return out
        if any(p.is_core and p.template_id == "event" for p in out):
            return out  # an expert already carries a part of it
        raws = [
            w.raw
            for p in out
            if isinstance(p.params, Mapping)
            and (w := p.params.get("window")) is not None
            and getattr(w, "raw", None)
        ]
        core = [p for p in out if p.is_core and isinstance(p.params, Mapping)]
        tests = set()
        if any(
            p.template_id == "caller"
            or (p.template_id == "record_time" and not p.params.get("quoted_text"))
            or CALL_CHANNEL in {str(c).strip().casefold() for c in p.params.get("channels") or ()}
            for p in core
        ):
            # a record_time with no quote is a call (core/audit/assumptions.py), and a count on
            # "call" counts calls (core/audit/checks/count.py)
            tests.add("call")
        counting = [p for p in core if p.template_id == "message_count"]
        # two copies of one count test one number: rows are counted once each by what they
        # test, so a duplicate never covers another number the claim states (CodeRabbit on #265)
        distinct = {repr(sorted((k, repr(v)) for k, v in p.params.items())) for p in counting}
        expected = {
            int(n) for p in counting if isinstance(n := p.params.get("expected_count"), int)
        }
        if counting:
            tests.add("count")
        if any(p.params.get("each_way") or not p.params.get("sent_by") for p in counting):
            # "13 messages exchanged between PETROV and @northstar" is the count of messages
            # between the two (case01 C03, signed gold), read by a count of both sides; a
            # one-way count or a sender row never reads an exchange
            tests.add("each_way")
        if any(p.params.get("each_way") for p in counting):
            # "messaged each other": a message from each side, read only by a count that sets
            # each_way; a total between the two may all be one side's (CodeRabbit on #265)
            tests.add("both_ways")
        # "answered" alone (`ANSWERED_S`) also says who took the call, so it is read only beside
        # a caller row that tests the direction (Claude review 2 on #304): "Item 1 answered a
        # call from (212) 555-0199" with no caller row keeps its event row
        if any(
            (d := p.params.get("duration_s"))
            and (tuple(d) != ANSWERED_S or any(q.template_id == "caller" for q in core))
            for p in core
        ):
            tests.add("length")
        if any(p.template_id == "contact_entry" for p in core):
            tests.add("contact")
        if any(p.template_id == "caller" for p in core):
            tests.add("direction")
        for p in core:
            if (w := p.params.get("window")) is not None and getattr(w, "tz", None):
                tests.add(f"tz:{w.tz}")
        if any(
            str(c).strip().casefold() != CALL_CHANNEL
            for p in core
            for c in p.params.get("channels") or ()
        ):
            # a row on an app reads an app word: "his WhatsApp app", "the messaging service"
            tests.add("app")
        if any(
            p.params.get("quoted_text")
            or (
                p.template_id in {"message_count", "no_contact"}
                and CALL_CHANNEL
                not in {str(c).strip().casefold() for c in p.params.get("channels") or ()}
            )
            for p in core
        ):
            # a row that reads messages: a quote's row, or a count or absence not on calls
            # alone; beside call rows alone a message's verbs are read by none (#312)
            tests.add("message")
        # the phones the kept rows search: a phone the claim names that none searches is a part
        # no check reads (Claude review on #265)
        # A phone counts as searched only when every row a check reads searches it: a sender
        # row on Item 2 beside a time row on Item 1 passes each on its own record, so a claim
        # naming Item 2 is no claim its checks tied to Item 2 (CodeRabbit on #265).
        checked = [p for p in core if p.template_id != "event" and _tested(p.template_id)]
        devices = (
            set.intersection(*({str(d) for d in p.params.get("device_ids") or ()} for p in checked))
            if checked
            else set()
        )
        # the lengths the rows test, as `duration_range` read them: "a second" is a length
        # only where it is part of one (Claude review on #279)
        lengths = {tuple(d) for p in core if (d := p.params.get("duration_s"))}
        words = self.unread_words(
            claim.text,
            raws,
            tests,
            counts=len(distinct),
            expected=expected,
            devices=devices,
            tested_lengths=lengths,
            # the core windows' own words: a zone the claim writes is read only where one of
            # them reads it (Claude duet on 1af1b61, #332)
            read_zones=[w.raw for p in core if (w := p.params.get("window")) is not None and w.raw],
            # the words each quote row reads (Claude duet on 3ef246f, #312)
            read_quotes=[
                str(q)
                for p in core
                if _tested(p.template_id) and (q := p.params.get("quoted_text"))
            ],
        )
        if not words and any(p.template_id not in WHOLE_APP_TEMPLATES for p in core):
            # "wrote on Telegram and Viber": a row searched on both apps finds the message on
            # either, and no check reads that it was on each (CodeRabbit on #265)
            words = self._apps_named_together(claim.text)
        if not words and (
            named := _PHONE_APP_WORD_RE.search(_HANDLE_RE.sub(" ", _unquoted(_nfc(claim.text))))
        ):
            # "sent an SMS" searched on an app that holds more than SMS ("Native Messages":
            # iMessage and SMS together, as LEAPP and a UFDR store them) may pass on an
            # iMessage; no check reads which of the two a row was (CodeRabbit on #265)
            wider = {
                str(c).casefold()
                for p in core
                for c in p.params.get("channels") or ()
                if str(c).casefold() in WIDER_APPS
            }
            if wider:
                words = [named.group(0).casefold()]
        if not words:
            # 'PETROV wrote "ok" and then "thanks"': each quoted message is a part of the
            # claim, and a check finds a quote's words inside a longer message, so one record
            # ("ok, thanks") may pass the rows for both. Code cannot show at fill time that two
            # quotes are two records, so two quoted messages always need an expert (CodeRabbit
            # on #265).
            # a quote that only names a party ('to the Kik user "ThisIs DFIRTwo,"') is no
            # message: a person's or an account's name, read without spaces or punctuation
            def key(x: str) -> str:
                return re.sub(r"[\W_]+", "", _nfc(x).casefold())

            names = {key(n) for n in self._names(claim.text)}
            flat = _flat(claim.text)
            quotes = [
                q
                for m in _QUOTE_SPAN_RE.finditer(flat)
                if (q := " ".join(_nfc(m.group(0)[1:-1]).casefold().split()))
                # a name only where the claim writes it as a party: in brackets, after "to",
                # "user", "account" and the like, or as a clause's subject, never 'wrote "ok"'
                # (CodeRabbit on #265)
                and not (key(q) in names and _quote_is_a_party(flat, m.start(), m.end()))
            ]
            if len(quotes) > 1:
                words = ["a second quoted message"]
        if not words:
            return out
        if "event" not in allowed_ids:
            shown = ", ".join(_as_written(claim.text, w) for w in words)
            raise Reject(f"the claim states more than its checks read ({shown})")
        return [*out, self._unread_event(out)]

    @staticmethod
    def _unread_event(out: list[Proposal]) -> Proposal:
        """The core event code adds for words no check reads: the first core assumption's
        parties, phones, window and apps."""
        allowed = TEMPLATES["event"].allowed
        base = next(p for p in out if p.is_core and isinstance(p.params, Mapping))
        event = {
            k: v
            for k, v in base.params.items()
            if k in allowed and k in (*PARTY_FIELDS, "device_ids", "window", "channels")
        }
        return Proposal("event", event, is_core=True, code_made=True, unread=True)

    def _add_meaning(
        self, claim: Claim, out: list[Proposal], allowed_ids: set[str], call_id: str | None
    ) -> list[Proposal]:
        """A claim whose type needs a meaning assumption (REQUIRED_TEMPLATES) and got none
        gets it from code on the claim's one quoted message (`the_quote`). Meaning has no
        check, so only the expert's acceptance can cover it: this keeps the claim's reading
        in front of the expert, and never makes Supported easier."""
        needed = REQUIRED_TEMPLATES.get(claim.claim_type, frozenset())
        if "meaning" not in needed or "meaning" not in allowed_ids:
            return out
        if any(p.template_id == "meaning" for p in out):
            return out
        quote, why = self._quote_and_why(claim, out)
        if quote is not None and (n := self._message_quotes(claim)) > 1:
            # 'PETROV wrote "ok" and REYES replied "fine", showing ...': the meaning of one of
            # them is not the claim's reading, and the other's writer may be untested.
            quote, why = None, f"the claim quotes {n} messages; code never picks one"
        if quote is None:
            why = f"meaning from the claim: no one quoted message ({why})"
            self._drop(claim, None, why, call_id)
            return out
        return [*out, Proposal("meaning", {"quoted_text": quote}, is_core=True, code_made=True)]

    def _message_quotes(self, claim: Claim) -> int:
        """How many quotes of the claim are messages: not empty, not a name, and led by what
        leads a message (_MESSAGE_CUE_RE)."""
        text, names = _nfc(claim.text), self._names(claim.text)
        return sum(
            1
            for m in _QUOTE_SPAN_RE.finditer(_flat(text))
            if m.group(0)[1:-1].strip()
            and m.group(0)[1:-1].strip().casefold() not in names
            and _MESSAGE_CUE_RE.search(text[: m.start()])
        )

    def _add_record_time(
        self, claim: Claim, para: str, out: list[Proposal], allowed_ids: set[str]
    ) -> list[Proposal]:
        """A claim that dates a quoted message ("On March 12, 2026, PETROV wrote ...") and got
        a sender assumption but no time range gets the record_time assumption from code: the
        sender's parties and words, in the one range the claim states. With no sender at all,
        the claim's one quoted message (`the_quote`) on the apps it names (`_message_apps`)
        and the one phone it writes, if any, with no party: "The Wickr message of May 7,
        2023, \"...\"", "received a Kik message reading \"...\"" (PAST-30 fill a). Whoever
        sent it stays untested, and coverage_gap still asks for a sender where the claim
        names a writer."""
        if "record_time" not in allowed_ids:
            return out
        if not (date_mentions(claim.text) or event_windows(claim.text, self._events())):
            return out  # no date the claim writes, and no day it ties to a defined event
        if _OTHER_ACT_RE.search(_unquoted(_nfc(claim.text))):
            # "On March 16, REYES deleted the message ... after receiving it from PETROV": the
            # date may be that act's, not the sending's, sender or no (Codex on #169)
            return out
        # A range only a model-read event or role holds is no check's: it does not stop this.
        if any(
            isinstance(p.params, dict) and p.params.get("window") and p.template_id in _TIMED
            for p in out
        ):
            return out
        senders = [p for p in out if p.template_id == "sender" and isinstance(p.params, dict)]
        if (
            not senders
            and not any(p.template_id == "sender" for p in out)
            and not _NAMES_A_WRITER_RE.search(_unquoted(_nfc(claim.text)))
            # "PETROV's Telegram message of March 12" names its writer too (Codex on #169).
            and not _NOT_A_PARTY_AFTER.search(_unquoted(_nfc(claim.text)))
        ):
            quote = self.the_quote(claim, out)
            apps = self._message_apps(claim.text) if quote else None
            phones = self._written_phones(_unquoted(_nfc(claim.text)))
            if quote is None or apps is None or len(phones) > 1:
                return out
            if not apps and _names_an_app_off_the_case(
                _unquoted(self._without_phone_names(_nfc(claim.text)))
            ):
                return out  # "the Signal message" on a case with no Signal (Codex on #169)
            if self._names_a_recipient(_unquoted(_nfc(claim.text))):
                # "REYES received a Telegram message reading ...": a time on anyone's
                # message would not keep the party the claim names (Codex on #169)
                return out
            senders = [Proposal("sender", {"quoted_text": quote}
                                | ({"channels": apps} if apps else {})
                                | ({"device_ids": sorted(phones)} if phones else {}))]  # fmt: skip
        if len(senders) != 1:
            return out
        sender = dict(senders[0].params)
        try:
            window = self._stated(
                claim,
                para,
                sender.get("device_ids", []),
                "record_time",
                None,
                str(sender.get("quoted_text", "")),
            )
        except Reject as e:
            self._drop(claim, None, f"record_time from the claim's date: {e}", None)
            return out
        allowed = TEMPLATES["record_time"].allowed
        params = {k: v for k, v in sender.items() if k in allowed} | {"window": window}
        return [*out, Proposal("record_time", params, is_core=True, code_made=True)]

    @staticmethod
    def _passes_quote_on(before: str, verb: re.Match[str], after: str) -> bool:
        """True when this quote word is a noun or a same-subject participle, so the verb
        before it still governs the quote. `after` is the claim's text after the quote."""
        word, ahead = verb.group(0).casefold(), before[: verb.start()]
        span = ahead[_last_end(_QUOTING_RE, ahead) :] if _QUOTING_RE.search(ahead) else ""
        if word in _NOUN_FORMS and _DIRECT_OBJECT.match(span):
            return not re.search(r"\w", before[verb.end() :])
        return (
            word in _SAME_SUBJECT_FORMS
            and bool(_SAME_CLAUSE.match(span))
            and not _SUBJECT_AFTER.search(after)
            and bool(_QUOTE_ENDS_CLAUSE.match(after))
        )

    def _not_the_writer(self, claim: Claim, p: _ProposalOut) -> str | None:
        """Why a model's sender row is refused: the claim's own words do not say, in a form code
        reads (core/audit/named_writer.py), that the row's party wrote the quoted words, or they
        say that somebody else did."""
        values = [*p.people, *p.handles, *(a.as_written for a in p.accounts)]
        if not values or not p.quoted_text:
            return None  # no party of the model's: `stated_sender` reads the claim itself
        text, its, people, parties = self._claim_parties(claim, p.quoted_text, values)
        if _quoted_in_part(claim.text, p.quoted_text):
            return "the row has only part of a quote of the claim, whose writer code does not read"
        if not its:
            return None
        rows: list[set[tuple[int, int]]] = []
        account: set[tuple[int, int]] = set()  # accounts and handles are one party together
        for value in values:
            v = _flat(_nfc(value.strip()))
            places = {sp for sp in parties if text[slice(*sp)].strip(_QUOTE_MARKS) == v}
            if value in p.people:
                rows.append(set(people.get(self._person(value), [])))
            else:
                account |= places
        if len(values) > len(p.people):
            rows.append(account)
        named = True
        for quote in its:  # every one: "DIAZ wrote (quote). Someone wrote (quote)."
            forms = named_writer.writers(text, quote, sorted(parties))
            # "PETROV texted REYES from @alex92": PETROV is the writer and @alex92 the account.
            # A row on the account is kept, and so is one on PETROV.
            wrote = {sp for sp, form in forms.items() if form != "account"}
            on_account = not p.people and all(r & set(forms) - wrote for r in rows)
            # "PETROV and @northstar wrote": the claim gets an event for the second writer
            others = wrote - set().union(*rows)
            others -= {sp for sp in others if forms[sp] == "joined" and text[sp[0]] == "@"}
            named &= bool(wrote) and (
                on_account or (not others and all(r & set(forms) for r in rows))
            )
        if named:
            return None
        return (
            f"code does not read in the claim that {', '.join(repr(v.strip()) for v in values)}"
            " wrote the quoted words"
        )

    def _claim_parties(
        self, claim: Claim, quoted: str, values: list[str]
    ) -> tuple[str, list[tuple[int, int]], dict[str, list[tuple[int, int]]], set[tuple[int, int]]]:
        """The claim's text, where it quotes these words, where it names each person, and where it
        names any party: people, handles, phone numbers, quoted names and the model's values."""
        text, said = _flat(_nfc(claim.text)), _flat(_nfc(quoted.strip()))
        quotes = [m.span() for m in _QUOTE_SPAN_RE.finditer(text)]
        its = [(a, b) for a, b in quotes if said in text[a:b]]
        # "ok" is not said again in "look here"
        whole = re.compile(rf"(?<!\w){re.escape(said)}(?!\w)")
        its = [(a, b) for a, b in its if whole.search(text[a:b])] or its
        out = list(text)
        known = {
            _nfc(x).strip(" ,.").casefold()
            for acc in self.data.accounts.values()
            for x in (acc.identifier, acc.display_name)
            if x
        } | {_nfc(v).strip(" ,.").casefold() for v in values}
        # 'PETROV wrote "ok" and then "ok"': one act, with one writer
        its = [
            (a, b)
            for i, (a, b) in enumerate(its)
            if not i or not _AND_AGAIN_RE.fullmatch(text[its[i - 1][1] : a])
        ]
        for a, b in quotes:  # a quoted name stays; "the courier is late" names nobody
            if said in text[a:b] or not self._quoted_name(text[a + 1 : b - 1], known):
                out[a:b] = " " * (b - a)
        outside = "".join(out)
        spans = {  # the full stop of "Jr." is the name's, not a sentence's end
            pid: [
                (a, b + bool(re.match(r"(?i:jr|sr)\.", outside[b - 2 : b + 1]))) for a, b in theirs
            ]
            for pid, theirs in self._person_spans(outside).items()
        }
        every = {sp for theirs in spans.values() for sp in theirs}
        # "Luis Diaz" is not also Pedro Diaz, whose last name it holds, nor "Luis Diaz Jr." a "Jr."
        people = {
            pid: [
                (a, b)
                for a, b in theirs
                if not any(s < b and a < e and e - s > b - a for s, e in every)
            ]
            for pid, theirs in spans.items()
        }
        parties = {sp for theirs in people.values() for sp in theirs}
        found = [
            m.span()
            for v in values
            for m in re.finditer(rf"(?<!\w){re.escape(_flat(_nfc(v.strip())))}(?!\w)", outside)
        ]
        found += [m.span() for m in _HANDLE_RE.finditer(outside)]
        for m in _PHONE_RE.finditer(outside):
            words = m.group(0).strip(" .,-")
            # "DIAZ (+12125550199) wrote", "DIAZ ((212) 555-0199) wrote": the outer brackets
            if words.startswith("(("):
                words = words[1:]
            if words.count(")") > words.count("("):
                words = words.removesuffix(")")
            if words.count("(") > words.count(")"):
                words = words.removeprefix("(")
            if phone_digits(words) is not None:
                start = m.start() + m.group(0).index(words)
                found.append((start, start + len(words)))
        for a, b in quotes:  # a quoted name, never other quoted words ("replied 'yes' to")
            name = text[a + 1 : b - 1].rstrip(" ,.")
            if (a, b) not in its and name.strip().casefold() in known:
                found.append((a + 1, a + 1 + len(name)))
        for a, b in sorted(found, key=lambda sp: sp[0] - sp[1]):  # the longest first
            if not any(s < b and a < e for s, e in parties):
                parties.add((a, b))
        return text, its, people, parties

    def _quoted_name(self, words: str, known: set[str]) -> bool:
        """True when quoted words are a person's or an account's name and nothing more."""
        name = words.strip(" ,.")
        if name.casefold() in known:
            return True
        try:
            spans = self._person_spans(name)
        except Reject:
            return False
        return any(a == 0 and b >= len(name) for theirs in spans.values() for a, b in theirs)

    def stated_sender(self, claim: Claim, quoted: str | None) -> str | None:
        """The person the claim names as the writer of the quoted words, or None.

        The verb nearest before the quote must be a verb of writing with a name right before
        it ("PETROV wrote to @northstar: ..."), at most QUOTE_REACH characters from the quote,
        and the name must match exactly one person the expert created. Nothing between the
        verb and the quote may hand the quote on (a sentence break, "who", "and", a
        possessive), and the name must not follow "of", "for", "posing as" and the like.
        Between them a phone number or a quoted name the case knows reads as one name, an
        app's name may stand ("by iMessage"), and "a message reading" leaves the verb before
        it governing (`_parties_as_names`). "by" or "via" must name an app. Anything else (no
        quote, words before it that forward, quote or share a message, "said", "answered", a
        name that is no person) names no writer."""
        if not quoted or not quoted.strip() or _quoted_in_part(claim.text, quoted):
            return None
        at = _nfc(claim.text).find(_nfc(quoted.strip()))
        if at < 0:
            return None
        before = _nfc(claim.text)[:at]
        after = _nfc(claim.text)[at + len(_nfc(quoted.strip())) :]
        if _PASSED_ON_RE.search(before):
            return None  # the words may be another's, handed on
        if errand := _ERRAND_RE.search(before):
            return self._errand_writer(claim.text, before, errand, after)
        verbs = [
            v for v in _QUOTING_RE.finditer(before) if not self._passes_quote_on(before, v, after)
        ]
        if not verbs or at - verbs[-1].end() > QUOTE_REACH:
            return None
        last = verbs[-1]
        match = next((m for m in _WRITER_RE.finditer(before) if m.end() == last.end()), None)
        if match is None:
            return None
        between = self._parties_as_names(before[last.end() :])
        if _HANDED_ON_RE.search(between) or (_CAPS_CLAUSE_RE.search(between)):
            return None  # the quote may be someone else's: fail closed, as for no writer
        if not self._plain_between(between):
            return None
        words = match.group(1).split()
        for i in range(len(words)):
            # What comes before this form of the name, capitalised words included ("A FRIEND
            # OF PETROV TEXTED"), must not make it someone else's. After a possessive a later
            # form may still name the writer ("PETROV'S ASSISTANT REYES TEXTED": REYES).
            prefix = " ".join([before[: match.start()], *words[:i]])
            if _NOT_THE_WRITER_BEFORE.search(prefix):
                return None
            if _POSSESSIVE_BEFORE.search(prefix):
                continue
            try:
                writer = self._person(" ".join(words[i:]))  # the longest form that names a person
            except Reject:
                continue
            return writer if self._alone_wrote(claim, quoted, writer) else None
        return None

    def _account_not_the_writers(self, claim: Claim, proposals: list[Proposal]) -> str | None:
        """Why "PETROV sent (quote) from (212) 555-0199" is not tested: nothing ties PETROV to the
        account. A time or event row naming both does not, since a message the number sent TO PETROV
        fits it too. An expert's link or owner, or a row on who used the account, ties them."""
        binders = self._binders(proposals)
        tied = {  # the people a row on who used an account names
            pid
            for i, people in binders.items()
            if proposals[i].template_id in ("person_identity", "authorship")
            for pid in people
        }
        for i, p in enumerate(proposals):
            params = p.params if isinstance(p.params, Mapping) else p.params.model_dump()
            quoted = params.get("quoted_text")
            if p.template_id != "sender" or not p.is_core or not quoted:
                continue
            low = _flat(_nfc(claim.text)).casefold()
            names = (_flat(_nfc(a.display_name or "").strip()) for a in self.data.accounts.values())
            values = [x for x in names if len(x) > 1 and x.casefold() in low]
            text, its, people, parties = self._claim_parties(claim, quoted, values)
            for quote in its:
                forms = named_writer.writers(text, quote, sorted(parties))
                wrote = {sp for sp, form in forms.items() if form != "account"}
                beside = {  # "DIAZ ("Kay R") wrote (quote)"
                    (a, b)
                    for a, b in parties
                    for pid in params.get("person_ids") or []
                    if any(e < a and re.fullmatch(r" \(\W?", text[e:a]) for _, e in people[pid])
                }
                if beside and not wrote:
                    return "the claim names an account beside the writer of the quoted words"
                on = {sp for sp in parties if forms.get(sp) == "account" or sp in beside}
                # "from ORLOV's phone"
                whose = {pid for pid, spans in people.items() if on & set(spans)}
                used = [text[slice(*sp)] for sp in on if not any(sp in x for x in people.values())]
                named = {pid for pid, spans in people.items() if spans}
                person = {sp for spans in people.values() for sp in spans}
                for a, b in parties - person if wrote else ():
                    # "DIAZ wrote REYES via (212) 555-0199": the number of one of the two
                    if (a, b) in forms or text[a] not in "+(@0123456789":  # "on LINE": an app
                        continue
                    if named_writer.VIA_RE.search(text[:a]):
                        its_people = self._owners([text[a:b]])
                        if not its_people or not its_people <= named:
                            return f"no assumption ties {text[a:b]} to a person the claim names"
                for pid, spans in people.items():
                    by_name = on and pid in (params.get("person_ids") or [])
                    if not wrote & set(spans) or (pid in tied and not by_name):
                        continue
                    owned = (self._owners(used) if used else set()) | whose or {pid}
                    if pid not in binders.get(i, {}) or owned != {pid}:
                        name = person_names(self.conn)[pid][0]
                        return f"the claim names {name} but no assumption ties them to the account"
        return None

    def _owners(self, written: list[str]) -> set[str]:
        """The people an expert's link or an owned phone ties to accounts a claim writes."""
        numbers = {n for x in written if (n := phone_digits(x)) is not None}
        ids = [
            acc.id
            for acc in self.data.accounts.values()
            if any(_same_number(n, acc) for n in numbers)
        ]
        row = Proposal("sender", {"handles": written, "account_ids": ids}, is_core=True)
        return set(self._binders([row]).get(0, {}))

    def _alone_wrote(self, claim: Claim, quoted: str, writer: str) -> bool:
        """True when the claim names this person, and nobody else, as the writer of the words
        (`named_writer.py`): not "PETROV and REYES wrote (quote)", "PETROV replied to the message
        (quote)"."""
        text, its, people, parties = self._claim_parties(claim, quoted, [])
        for q in its:
            forms = named_writer.writers(text, q, sorted(parties))
            wrote = {sp for sp, form in forms.items() if form != "account"}
            if not wrote or not wrote <= set(people.get(writer, [])):
                return False
        return bool(its)

    def _errand_writer(
        self, claim_text: str, before: str, m: re.Match[str], after: str
    ) -> str | None:
        """The person who instructed, when 'X instructed Y [by App] to <errand>, writing'
        leads the quote: X must be exactly one person the expert created and not Y, the app
        one the claim names, the errand plain lower-case words, and the quote must end the
        sentence with no new subject after it. Anything else names no writer."""
        errand = m.group("errand").split()
        if any(w in _ERRAND_STOP for w in errand):
            return None
        app = m.group("app")
        if app is not None and app.casefold() not in {
            a.casefold() for a in self._named_apps(claim_text)
        } | {
            w.casefold()
            for a in self._named_apps(claim_text)
            for w in (*CHANNEL_WORDS.get(a.casefold(), ()), *APP_ALIASES.get(a.casefold(), ()))
        }:
            return None
        if _SUBJECT_AFTER.search(after) or not _QUOTE_ENDS_CLAUSE.match(after):
            return None
        prefix = before[: m.start("name")]
        if _NOT_THE_WRITER_BEFORE.search(prefix) or _POSSESSIVE_BEFORE.search(prefix):
            return None
        writer = self._person_named(m.group("name"))
        to = self._person_named(m.group("to"))
        if writer is None or writer == to:
            return None
        return writer

    def received_from(self, claim: Claim, quoted: str | None) -> dict[str, list[str]] | None:
        """The party a quoted message came from when the claim says so right after the quote
        ('... "ok" after receiving it from X.'), as sender parameters, or None. X must be one
        person the expert created, or one account on the one app the claim names, found by
        its exact identifier. Words before the quote that hand it on or name a writer refuse."""
        if not quoted or not quoted.strip() or _quoted_in_part(claim.text, quoted):
            return None
        text = _nfc(claim.text)
        at = text.find(_nfc(quoted.strip()))
        if at < 0:
            return None
        before, after = text[:at], text[at + len(_nfc(quoted.strip())) :]
        m = _RECEIVED_FROM_RE.match(after)
        if m is None or _PASSED_ON_RE.search(before) or _QUOTING_RE.search(before):
            return None
        if _ATTRIBUTED_BEFORE_RE.search(_unquoted(before)):
            # "kept PETROV's Telegram message": the one it came from need not have written it
            return None
        who = m.group("who").strip()
        person = self._person_named(who)
        if person is not None:
            return {"person_ids": [person]}
        apps = self._named_apps(claim.text)
        if len(apps) != 1:
            return None
        try:
            ids = self._accounts(_Account(as_written=who, app=apps[0]), [], claim.text)
        except Reject:
            return None
        if len({self.data.accounts[a].key for a in ids}) != 1:
            return None
        return {"account_ids": sorted(ids)}

    def _parties_as_names(self, between: str) -> str:
        """The words between the writer's verb and the quote, with each party written as
        something other than a name read as one name ("Party"): a phone number ("to (919)
        888-7386"), and a quoted name of a person or an account ('the Discord user "josh
        #3283"'). "reading" right after a message ('a Signal message to (919) 888-7386
        reading "..."') is the message's words, so it is dropped: the verb before still
        governs. Any other quote between stays and refuses the writer."""
        names = self._names(between)

        def quoted(m: re.Match[str]) -> str:
            return " Party " if m.group(0)[1:-1].strip().casefold() in names else m.group(0)

        def number(m: re.Match[str]) -> str:
            # Only the number becomes "Party": a sentence's full stop after it stays, so a
            # new sentence still hands the quote on ("to (919) 888-7386. REYES: ..."; Codex).
            raw = m.group(0)
            words = raw.strip(" .,-")
            if phone_digits(words) is None:
                return raw
            at = raw.find(words)
            return raw[:at] + " Party " + raw[at + len(words) :]

        out = _QUOTE_SPAN_RE.sub(quoted, _nfc(between))
        out = _PHONE_RE.sub(number, out)
        return _READING_RE.sub(r"\1", out)

    def _plain_between(self, between: str) -> bool:
        """True when every word between the writer's verb and the quote is on the list that
        cannot hand the quote on (see _BETWEEN_WORDS)."""
        persons = person_names(self.conn)
        names = {part for full, _ in persons.values() for part in _nfc(full).casefold().split()}
        # An alias counts only whole: each place one is written stands in as one known name
        # word, so "Big" alone (of "Big Dan") is no name word (Baker Eval on #186).
        between = _nfc(between)
        found = sorted(
            (
                span
                for _, aliases in persons.values()
                for a in aliases
                for span in either_spans(a, between)
            ),
            key=lambda span: (span[0], -span[1]),
        )
        kept: list[tuple[int, int]] = []
        for span in found:  # the longest first where two start alike; never overlapping
            # Only an alias written with plain spacing or joiners stands in: across a new line,
            # a dash or a colon it may carry a new label ("Big\nDan: 'ok'"; Codex on #186).
            plain = re.fullmatch(r"\w+(?:(?:[ \t]+|[-_.'’])\w+)*", between[slice(*span)])
            if plain and (not kept or span[0] >= kept[-1][1]):
                kept.append(span)
        # The stand-in is a word of its own that every check below reads as a known name, not
        # a stored name fragment ("B." of "B. Smith" would not survive; Codex on #186).
        written = between
        if kept:
            names.add(_ALIAS_STAND_IN.casefold())
        for start, end in reversed(kept):
            between = between[:start] + _ALIAS_STAND_IN + between[end:]
        apps = {c.casefold() for c in self.channels()} | {
            w.casefold() for words in APP_ALIASES.values() for w in words if " " not in w
        }
        if "\n" in between or "\r" in between:
            return False  # a new line can carry a new label ("REYES\nSMITH: 'ok'")
        mixed_case = bool(re.search(r"[a-z]", re.sub(r"@[\w.-]+", "", written)))
        last_end, last_capital = 0, False  # the word before: where it ends, and its kind
        last_digit = by_app = False  # by_app: "by" or "via" must name an app ("by iMessage")
        for m in re.finditer(r"@[\w.-]+|\w[\w'’.-]*", between):
            word = m.group(0)
            w = re.sub(r"['’]s$", "", word.casefold()).strip(".'’-")
            # Between words only spaces and commas ("2:31" aside): a dash, a bracket or a
            # colon can set a new label on the quote ("REYES — @northstar: 'ok'").
            gap = between[last_end : m.start()]
            if not (re.fullmatch(r"[\s,]*", gap) or (gap == ":" and last_digit and w.isdigit())):
                return False
            if by_app and w not in apps:
                return False  # "a message by PETROV": PETROV may be the writer
            by_app = w in ("by", "via")
            known = (
                word.startswith("@")
                or w.isdigit()
                or w in _BETWEEN_WORDS
                or w in _TITLES
                or (w in names and word[0].isupper())  # "Will", not the word "will"
                or w in apps  # "by iMessage": an app's name, in any case
            )
            # A capitalised word that is no created person may be a name, but not right after
            # another capitalised word: "REYES SHOT BACK" is a clause of its own.
            right_after = last_capital and not between[last_end : m.start()].strip()
            if not known and not (mixed_case and word[0].isupper() and not right_after):
                return False
            last_end = m.end()
            last_capital = (word[0].isupper() and w not in _TITLES) or word.startswith("@")
            last_digit = w.isdigit()
        # After the last word only a comma or a colon, then the quote's opening mark. A colon
        # after a list ("REYES, then REYES: 'ok'") may label the quote, so not both.
        tail = between[last_end:]
        if by_app or not re.fullmatch(r"\s*[,:]?\s*[\"'“‘]*\s*", tail):
            return False
        return not (":" in tail and "," in between[:last_end])

    def _party_name_spans(self, text: str) -> list[tuple[int, int]]:
        """Where the text names any person the expert created (`_person_spans`), or none when
        an alias is written in another case: a month name there still counts as a period."""
        try:
            return [sp for spans in self._person_spans(text).values() for sp in spans]
        except Reject:
            return []

    def _count_words(self, claim_text: str) -> str:
        """The claim with every name of a phone, a person or a number blanked out by letters,
        same length: the "1" of "Item 1" and the "2" of "TARGET PHONE 2" count nothing
        ("Item 1 exchanged WhatsApp messages", "Item 1 had calls"; filler 44)."""
        text = _nfc(claim_text)
        bare = _unquoted(text)
        spans = self._party_name_spans(bare)
        for named in (self._phone_spans, self._numbers_named):
            try:
                spans += [(st, en) for _, st, en in named(bare)]
            except Reject:
                pass  # a name in lower case, which the readers of each name refuse themselves
        out = list(text)
        for st, en in spans:
            out[st:en] = "x" * (en - st)
        return "".join(out)

    def _names_written(self, text: str) -> frozenset[str]:
        """The names the case's records give, as the claim writes them outside quotes: a
        person the expert created or an alias of theirs (`_person_spans`), and a phone's name
        (`_phone_spans`). None when a name is written in lower case (`_person_spans` refuses
        it), so no name slot of `_main_clause_quote` is filled (safe side)."""
        bare = _unquoted(_flat(_nfc(text)))
        try:
            persons = [sp for spans in self._person_spans(bare).values() for sp in spans]
        except Reject:
            return frozenset()
        at = [*persons, *((st, en) for _, st, en in self._phone_spans(bare))]
        return frozenset(bare[st:en].strip() for st, en in at if bare[st:en].strip())

    def _check_names(self, claim_text: str, template_id: str, what: str) -> None:
        """A date or a call's length is tested only when everybody and every place the claim
        names is a person, a phone, an account, an app or a defined event of the case. "On
        June 2, the FBI received the message from REYES" and "REYES spoke with DIAZ at Walmart
        on June 2" are whole sentences of `plain_sentence.py`, and neither day is the message's
        or the call's."""
        if _tested(template_id) and (unknown := self._names_unknown(claim_text)[0]):
            raise Reject(
                f"the claim names {unknown[0]!r} beside the {what}, whom the case does not know:"
                " it may be another act's"
            )

    def _names_unknown(self, claim_text: str) -> tuple[list[str], list[str]]:
        """The names the claim writes outside quotes that nobody and nothing in the case has,
        and those only an account has (a contact saved as "Kay")."""
        text = _unquoted(_flat(_nfc(claim_text)))
        try:
            known = [sp for spans in self._person_spans(text).values() for sp in spans]
        except Reject:
            known = []
        known += [(st, en) for _, st, en in self._phone_spans(text)]
        known += [(st, en) for _, st, en in account_names.written(self.conn, text)]
        # "On March 21, the day after the RAID": the expert defined the event. "At the MEETING"
        # is a place, and which contact it leaves out no check reads.
        known += [
            (st, en)
            for e in self._events()
            for st, en in case_events.spans(e.name, text)
            if re.search(r"\b(?:after|before|of|following)\s+(?:the\s+)?$", text[:st], re.I)
        ]

        def inside(at: tuple[int, int], spans: list[tuple[int, int]]) -> bool:
            return any(a <= at[0] and at[1] <= b for a, b in spans)

        rest: list[tuple[int, int]] = []
        for st, en in plain_sentence.names(text):
            if not inside((st, en), known):
                # "Telegram/Viber", "a second-WhatsApp call": each part is a name of its own
                rest += [
                    (st + m.start(), st + m.end())
                    for m in re.finditer(r"[^/:-]+", text[st:en])
                    if re.search(r"[^\W\d_]", m.group(0))
                    and (m.group(0) == text[st:en] or not plain_sentence.listed(m.group(0)))
                ]
        rest = [at for at in rest if not inside(at, known)]
        if not rest:
            return [], []
        low = text.casefold() if len(text.casefold()) == len(text) else text.lower()

        def written(names: Iterable[str]) -> list[tuple[int, int]]:
            words = {tuple(_nfc(x).casefold().split()) for x in names}
            return [
                m.span()
                for w in words
                if w and w[0] in low
                for m in re.finditer(rf"(?<!\w){r'[\s-]+'.join(map(re.escape, w))}(?!\w)", low)
            ]

        apps = written(self.channels())
        rest = [at for at in rest if not inside(at, apps)]
        saved = written(
            x for a in self.data.accounts.values() for x in (a.identifier, a.display_name) if x
        )
        contacts = {sp for sp in saved if any(inside(at, [sp]) for at in rest)}
        return (
            [text[slice(*at)] for at in rest if not inside(at, saved)],
            # the longest where one name holds another ("Marc" in "Marc Garage")
            [
                text[a:b]
                for a, b in sorted(contacts)
                if not inside((a, b), [*(contacts - {(a, b)})])
            ],
        )

    def _person_spans(self, text: str) -> dict[str, list[tuple[int, int]]]:
        """Person id -> where the text names that person the expert created: their name
        (whole, or the last name, _name_spans) or an alias the expert gave them, whole only,
        with or without its leading "the", and in capitals if the alias is (core/identity/
        aliases.either_spans). An alias two persons share names neither
        (core/identity/aliases.person_names)."""
        persons = person_names(self.conn)
        for _, aliases in persons.values():
            for a in aliases:
                if low := either_lowered(a, text):
                    raise Reject(_lowered(_nfc(text)[slice(*low[0])], f"the alias {a!r}"))
        by_alias = {
            pid: [sp for a in aliases for sp in either_spans(a, text)]
            for pid, (_, aliases) in persons.items()
        }
        found = {
            pid: [
                *(_name_spans(text, _nfc(full.strip())) if full and full.strip() else []),
                *by_alias[pid],
            ]
            for pid, (full, _) in persons.items()
        }
        # A name inside another person's alias is that alias: "Big Reyes" (PETROV's) is not
        # also REYES (Codex on #186).
        return {
            pid: [
                (s, e)
                for s, e in spans
                if not any(
                    a <= s and e <= b and (a, b) != (s, e)
                    for other, theirs in by_alias.items()
                    if other != pid
                    for a, b in theirs
                )
            ]
            for pid, spans in found.items()
        }

    def _person(self, name: str) -> str:
        """The one person a model's name answer is: their whole name or last name, or an
        alias the expert gave them, written whole (core/identity/aliases.spans, #181)."""
        written = _nfc(name.strip())
        hits = self._persons_answered(written)
        number = account_names.designated(self.conn, written)
        if number is not None and hits:
            # A person added after the expert named the number (Codex on #209): never pick one.
            raise Reject(_both(name, f"the number {number} as the expert named it"))
        if not hits:
            if number is not None:
                # A number the document names is never a person: no identity link follows.
                raise Reject(
                    f"{name!r} is the number {number} as the expert named it, not a person;"
                    " write it as an account"
                )
            if self._named_device(written) is not None:
                raise Reject(f"{name!r} is a phone, not a person; write it as a phone")
        if len(hits) != 1:
            found = "no person" if not hits else f"{len(hits)} persons"
            raise Reject(f"{name!r} matches {found} the expert created")
        return hits[0]

    def _persons_answered(self, written: str) -> list[str]:
        """The persons the expert created whom a whole answer names: their whole name or last
        name, or an alias, whole, with or without a leading "the" ("COURIER" for "the
        COURIER"). An alias is the whole answer as the alias matcher reads it, so "@subject-1"
        (a handle) is not "SUBJECT-1" (Codex on #186)."""
        n = written.casefold()
        hits = []
        for pid, (full, aliases) in person_names(self.conn).items():
            parts = _nfc(full.strip()).casefold().split()
            if (
                n == " ".join(parts)
                or (parts and n == parts[-1])
                or any(alias_answers(a, written) for a in aliases)
            ):
                hits.append(pid)
        return hits

    def _written_phones(self, text: str) -> set[str]:
        """The devices the text writes by id, source id, label or a name the expert gave them
        ("the TARGET PHONE", "Item 1"), compared as `_device` compares: case and spacing do
        not count."""
        return {did for did, _, _ in self._phone_spans(text)}

    def _phone_spans(self, text: str) -> list[tuple[str, int, int]]:
        """(device, start, end) for each place `_written_phones` finds a device written. A name
        the expert gave a phone is found with or without its leading "the" ("SAMSUNG exchanged
        ..." for "the SAMSUNG"), as a model's answer is (device_names.keys; Codex on #210),
        the outermost where two overlap. A name written only inside a handle or an address
        ("to @SMS" for a phone named "the SMS") is no phone's (CodeRabbit on #265); a form
        that is the whole handle or address is still read."""
        named = logged_names(self.conn)
        found: set[tuple[str, int, int]] = set()
        handles = [m.span() for rx in (_HANDLE_RE, _WEB_ADDRESS_RE) for m in rx.finditer(text)]
        for did, sid, label in self.conn.execute("SELECT id, source_id, label FROM devices"):
            names = named.get(did, [])
            forms = [*(x for x in (did, sid, label) if x), *names]
            forms += [b for n in names if (b := without_the(n)) != n]
            for x in dict.fromkeys(forms):
                if not name_key(x):
                    continue
                pattern = r"(?<!\w)" + r"\s*".join(map(re.escape, name_key(x))) + r"(?!\w)"
                for m in re.finditer(pattern, text, re.I):
                    if any(
                        a <= m.start() and m.end() <= b and (a, b) != m.span() for a, b in handles
                    ):
                        continue  # "@SMS": a handle, not the phone "the SMS"
                    if x not in (did, sid, label) and in_lower_case(x, m.group(0)):
                        # "the samsung" for the expert's "the SAMSUNG": it may be any Samsung
                        raise Reject(_lowered(m.group(0), f"the phone name {x!r}"))
                    found.add((did, *m.span()))
        return sorted(
            (d, s, e)
            for d, s, e in found
            if not any(o[0] == d and o[1] <= s and e <= o[2] and o != (d, s, e) for o in found)
        )

    def _numbers_named(self, text: str) -> list[tuple[str, int, int]]:
        """(identifier, start, end) where the text writes a name the expert gave a number or an
        account ("the BURNER", core/review/account_names.py): code reads it as that number or
        id wherever it reads a party from the claim's words, and never as a person. A name in
        capitals written in lower case ("a burner phone") is refused: it may be the number or
        an ordinary word."""
        if low := account_names.lowered(self.conn, text):
            ident, start, end = low[0]
            raise Reject(_lowered(_nfc(text)[start:end], f"the name the expert gave {ident}"))
        return account_names.written(self.conn, text)

    def _named_spans(self, text: str, account_id: str) -> list[tuple[int, int]]:
        """Where the text writes a name the expert gave a number or id this account holds
        (account_names.holds: a call log's bare digits hold the number; a Telegram user id's
        digits hold no number, Codex on #211)."""
        a = self.data.accounts.get(account_id)
        if a is None:
            return []
        return [
            (start, end)
            for ident, start, end in self._numbers_named(text)
            if account_names.holds(ident, a.identifier or "", a.app or "")
        ]

    def _names_a_number(self, claim_text: str) -> bool:
        """True when the claim, outside quoted words, writes a name the expert gave a phone
        number: it writes that number, as `_writes_a_number` reads one."""
        return any(
            self._named_number(ident) is not None
            for ident, _, _ in self._numbers_named(_unquoted(_nfc(claim_text)))
        )

    def _device(self, phone: str) -> str:
        """The device a phone name means: its id, source id or label, or a name the expert
        gave it (core/review/device_names.py)."""
        hits = self._devices_named(phone)
        if len(hits) != 1:
            raise Reject(f"phone {phone!r} matches {len(hits)} devices")
        return hits[0]

    def _devices_named(self, phone: str) -> list[str]:
        """The devices a phone name means, compared with or without a leading "the" ("the
        SAMSUNG" and "SAMSUNG" are one name, device_names.keys)."""
        want = phone_keys(phone)
        named = logged_names(self.conn)
        return [
            did
            for did, sid, label in self.conn.execute(
                "SELECT id, source_id, label FROM devices ORDER BY id"
            )
            if want & set().union(*(phone_keys(x) for x in (did, sid, label) if x))
            # a name in capitals only in capitals: "samsung" is not "the SAMSUNG" (#209)
            or any(want & phone_keys(n) and not in_lower_case(n, phone) for n in named.get(did, []))
        ]

    def _named_device(self, words: str) -> str | None:
        """The one device these words name, or None."""
        hits = self._devices_named(words)
        return hits[0] if len(hits) == 1 else None

    def _channels(self, claim_text: str, names: list[str], template_id: str = "") -> list[str]:
        vocab = {c.casefold(): c for c in self.channels()}
        out = []
        for name in names:
            canon = vocab.get(name.strip().casefold())
            if canon is None:
                raise Reject(f"channel {name!r} is not an app in this case")
            words = CHANNEL_WORDS.get(canon.casefold(), (canon.casefold(),))
            by_phone = canon.casefold() == CALL_CHANNEL and _SPOKE_BY_PHONE_RE.search(
                _unquoted(claim_text)
            )
            if not by_phone and not any(_has_word(claim_text, w) for w in words):
                # a count or absence on an app that holds several services reads the one the
                # claim names, when the case stores it (`_service_scope`); it is rebound later
                services = template_id in WHOLE_APP_TEMPLATES and bool(
                    self._as_services(claim_text, [canon])
                )
                self._alias(claim_text, canon, vocab, "" if services else template_id)
            out.append(canon)
        return sorted(set(out), key=str.lower)

    def _names_channel(self, claim_text: str, channel: str, template_id: str = "") -> bool:
        """True when the words name this case app the way `_channels` requires."""
        try:
            self._channels(claim_text, [channel], template_id)
        except Reject:
            return False
        return True

    @staticmethod
    def _alias(claim_text: str, canon: str, vocab: dict[str, str], template_id: str) -> None:
        """Raises Reject unless the claim names this app by a word APP_ALIASES gives it, and
        no other app in the case goes by that word."""
        said = [w for w in APP_ALIASES.get(canon.casefold(), ()) if _has_alias(claim_text, w)]
        if not said:
            raise Reject(f"the claim does not name the channel {canon!r}")
        # The claim may write another export's full name for that word, "Wickr Me" for a case
        # that holds only Wickr Pro: it means that app, not this one (Codex on #150).
        for k, words in APP_ALIASES.items():
            if k != canon.casefold() and set(words) & set(said) and _has_word(claim_text, k):
                raise Reject(f"the claim names {_as_written(claim_text, k)!r}, not {canon!r}")
        for w in said:
            others = sorted(
                c
                for k, c in vocab.items()
                if c != canon
                and (
                    k == w.casefold()
                    or w in APP_ALIASES.get(k, ())
                    or w.casefold() in CHANNEL_WORDS.get(k, ())
                )
            )
            if others:
                shown = _as_written(claim_text, w)
                raise Reject(
                    f"the claim's {shown!r} could be {canon!r} or {', '.join(map(repr, others))}"
                )
        if canon.casefold() in WIDER_APPS and template_id in WHOLE_APP_TEMPLATES:
            shown = _as_written(claim_text, said[0])
            raise Reject(
                f"{canon!r} holds more than the claim's {shown!r} names, so no count or"
                " absence is read on it"
            )

    def _call_log_account(self, acc: _Account, claim_text: str, template_id: str) -> _Account:
        """A number the model wrote on the call channel ("call") as if it were an app is a
        number in the phone's call log, on the terms ruling R1 reads a call there: the claim
        is about a call and names no app, the case has a call log, and the words are a phone
        number. A count or an absence reads every record on the app it searches, so only when
        the claim's one kind of contact is calls (`calls_alone`: "no call history with
        (212) 555-0199"); "no contact with (212) 555-0199" read on the call log alone would
        miss texts with the number (Greptile on #253). A count of calls reads the call log
        (`_count_calls`), and an absence reads every app's calls with the number
        (`_absence_parties`). Otherwise the account is left as written, and an app no account
        is on still matches nothing."""
        app = acc.app.strip().casefold()
        if (
            app in _CALL_CHANNEL_WORDS
            and (template_id not in WHOLE_APP_TEMPLATES or calls_alone(claim_text))
            and _CALL_WORD_RE.search(_unquoted(_nfc(claim_text)))
            and not any(a.app.casefold() == app for a in self.data.accounts.values())
            and NATIVE_CALL_APP in self.channels()
            and phone_digits(acc.as_written) is not None
            and not self._named_apps(claim_text)
            and not _names_an_app_off_the_case(_unquoted(_nfc(claim_text)))
        ):
            return _Account(as_written=acc.as_written, app=NATIVE_CALL_APP)
        return acc

    def _text_message_account(
        self, acc: _Account, claim_text: str, template_id: str, channels: list[str]
    ) -> _Account:
        """A number the model wrote on no app ("unknown", "SMS", "text") in a claim about a
        text message is a number on the phone's own messaging app, when the case has exactly
        one app of a phone's own messages that holds messages (Android or iOS "Native
        Messages", or "SMS"), the claim names no other app, and the check reads one quoted
        message (sender, record_time, meaning). A count or an absence reads every record on
        the app it searches, so it is never rewritten; and since "unknown" is the phone's call
        log, a text message's number is never read there either: for those templates, or when
        the case has no such app or more than one, or the claim names another app, the number
        is refused (Greptile on #253: an absence read on one app misses the others). Other
        templates, and a claim that also names a call (which record the number is on is not
        known), are left as written."""
        app = acc.app.strip().casefold()
        if app not in _TEXT_CHANNEL_WORDS:
            return acc
        if app != NATIVE_CALL_APP and any(app == c.casefold() for c in self.channels()):
            return acc  # the case has an app by that name ("SMS"): the model named it
        bare = _ADDRESS_RE.sub(" ", _unquoted(_nfc(claim_text)))
        if not _TEXT_MESSAGE_RE.search(bare) or _CALL_WORD_RE.search(bare):
            return acc
        written = acc.as_written.strip()
        named_ident = account_names.designated(self.conn, written)
        number = phone_digits(written) if named_ident is None else self._named_number(named_ident)
        if number is None or template_id not in MESSAGE_TEXT_TEMPLATES | WHOLE_APP_TEMPLATES:
            return acc  # a name or an id, or an identity: `_accounts` reads it as before
        phone_apps = self._phone_message_apps()
        why = None
        if template_id in WHOLE_APP_TEMPLATES:
            why = "a count or an absence would miss the messages on every other app"
        elif _names_an_app_off_the_case(bare) or set(self._named_apps(claim_text)) - set(
            phone_apps
        ):
            why = "the claim names another app"
        elif len(phone_apps) != 1:
            why = f"the case holds {len(phone_apps)} apps of a phone's own messages, not one"
        elif any(c.casefold() != phone_apps[0].casefold() for c in channels):
            why = f"the proposal's channels are not {phone_apps[0]!r}"
        if why is not None:
            raise Reject(f"{written!r} is a text message's number on no app, and {why}")
        return _Account(as_written=acc.as_written, app=phone_apps[0])

    def _phone_message_apps(self) -> list[str]:
        """The apps of a phone's own messages ("SMS", "MMS", "iMessage", or an export's
        "Native Messages") that hold any message thread in the case."""
        with_threads = {r[0] for r in self.conn.execute("SELECT DISTINCT app FROM threads")}
        return [
            app
            for app in self.channels()
            if app != CALL_CHANNEL
            and app in with_threads
            and (namespace(app) == "tel" or app.strip().casefold() in WIDER_APPS)
        ]

    def _accounts(
        self, acc: _Account, device_ids: list[str], claim_text: str = "", one_number: bool = True
    ) -> set[str]:
        """The accounts on the model's app with this identifier. A number finds every account
        on that app whose identifier is the same number, however it is written ("(919)
        888-7386", "+19198887386", "19198887386@s.whatsapp.net"), on a phone app, the phone's
        call log, or an app the claim names: a number alone never picks the app. They are one
        party: the same digits, only the formatting differs (ruling R6). Not for a contact
        entry (`one_number` False), which names the one account written exactly so, or else the
        only one that holds the number."""
        app = acc.app.strip().casefold()
        ident = _WRITTEN_ID_LABEL_RE.sub("", acc.as_written.strip())
        # A name the expert gave a number or id ("the BURNER") is that identifier, and the
        # rules below still apply to it: a number alone never picks the app.
        named_ident = account_names.designated(self.conn, acc.as_written)
        if named_ident is not None:
            if self._persons_answered(_nfc(acc.as_written.strip())):
                raise Reject(_both(acc.as_written, f"the number or id {named_ident}"))
            ident = named_ident
        want = key(acc.app, ident)
        sources = set(self.data.sources_for(device_ids)) if device_ids else None
        mine = [
            a
            for a in self.data.accounts.values()
            if a.app.casefold() == app and (sources is None or a.source_id in sources)
        ]
        hits = {a.id for a in mine if a.key == want}
        # An account shown by name only is itself alone (`account_key`): the name finds it when
        # no other account on the app is written so.
        shown = {a.id for a in mine if name_only(a.key) and key(a.app, a.identifier) == want}
        written = len({self.data.accounts[a].key for a in shown}) + bool(hits)
        if shown and written > 1:
            raise Reject(
                f"{written} accounts on {acc.app} are written"
                f" {acc.as_written!r}, and the export shows no identifier for"
                f" {'any of them' if not hits else 'at least one'}; which one the claim means is"
                " not known"
            )
        hits |= shown
        number = phone_digits(ident) if named_ident is None else self._named_number(ident)
        named = app == NATIVE_CALL_APP or self._app_named(claim_text, acc.app)
        if number is None and named_ident is None and named:
            jid = _jid_number(ident, mine)
            if jid is not None and hits:
                # "12125550199" is one account's whole id and another's WhatsApp number
                raise Reject(
                    f"{acc.as_written!r} on {acc.app} is one account's id and another's number;"
                    " which one the claim means is not known"
                )
            number = jid
        if number is not None and named:
            # One number written two ways on one app ("+19195677484" and "9195677484", from two
            # databases) is one party: the same digits, only the formatting differs (ruling
            # R6). Display names, addresses and user ids are never read as numbers.
            same = {a.id for a in mine if _same_number(number, a)}
            if one_number:
                hits |= same
            elif not hits and len(same) == 1:
                # A contact entry written another way ("(212) 555-0122") still names the one
                # account that holds the number, when no account is written exactly so.
                hits = same
        if not hits:
            raise Reject(f"{acc.as_written!r} on {acc.app} matches no account in the case")
        return hits

    def _named_number(self, identifier: str) -> str | None:
        """The phone number an identifier the expert named is, as its digits, or None for an
        id that is no number (Codex on #209). A number written as a number ("+1 (720)
        555-0186") or a WhatsApp id ("12125550122@s.whatsapp.net") is one. Bare digits
        ("12125550122") are one when a phone app's or the call log's account holds that number
        (account_names.holders); digits that only an app's user id holds ("7001002345" on
        Telegram) are not, so they never find a phone's account."""
        if (d := phone_digits(identifier)) is not None:
            return d
        ident = identifier.strip()
        jid = re.fullmatch(r"(\d{8,15})@s\.whatsapp\.net", ident)
        if jid is not None:
            return jid.group(1)
        d = account_names.number_digits(ident) if re.fullmatch(r"\d{8,15}", ident) else None
        if d is not None and any(
            namespace(a.app) == "tel" or a.app == NATIVE_CALL_APP
            for h in account_names.holders(self.conn, ident)
            if (a := self.data.accounts.get(h)) is not None
        ):
            return d
        return None

    def _names_an_app_the_case_lacks(self, bare: str) -> bool:
        """True when the words name an app (`_names_an_app_off_the_case`) that is none of the
        case's apps the claim names: "Signal" beside "Telegram" on a case with no Signal, but
        not "Facebook" or "Messenger" inside a named "Facebook Messenger", nor "Wickr" for a
        case's "Wickr Pro". "video" is a kind of message or call, not an app (`_CALL_KIND_RE`
        reads it for calls, `unread_words` for messages). A handle ("@viber") names an
        account, not an app (CodeRabbit on #265)."""
        bare = _HANDLE_RE.sub(" ", bare)
        # each mention apart: "Facebook" alone beside a held "Facebook Messenger" is an app the
        # case lacks, while the "Facebook" inside "Facebook Messenger" is not (CodeRabbit on
        # #265)
        held = [sp for a in self._named_apps(bare) for sp in self._app_mentions(bare, a)]
        for rx in (
            _OTHER_CALL_APPS_RE,
            _OTHER_CALL_APPS_CAP_RE,
            _OTHER_MESSAGE_APPS_RE,
            _OTHER_MESSAGE_APPS_CAP_RE,
        ):
            for m in rx.finditer(bare):
                if " ".join(m.group(0).casefold().split()) == "video":
                    continue
                if not any(a <= m.start() and m.end() <= b for a, b in held):
                    return True
        return False

    def _named_apps(self, claim_text: str) -> list[str]:
        """The apps the claim names the way `_channels` requires, phone apps aside (a phone
        app is never picked by the words). An app's name inside an address names no app
        ("thisisdfirtwo@gmail.com"), and neither does one inside a quoted message ('texted
        "use Telegram"'; Codex on #164)."""
        # a handle ("to @viber on Telegram") names an account, not an app (CodeRabbit on #265)
        words = _HANDLE_RE.sub(" ", _ADDRESS_RE.sub(" ", _unquoted(claim_text)))
        named = []
        for app in self.channels():
            if app == CALL_CHANNEL or namespace(app) == "tel":
                continue
            try:
                self._channels(words, [app])
            except Reject:
                continue
            named.append(app)
        return self._longest_mentions(words, named)

    @staticmethod
    def _app_mentions(text: str, app: str) -> list[tuple[int, int]]:
        """Where the words write the app by its name or a short name (APP_ALIASES). The words of
        a name of several words may be joined by spaces, a line break or hyphens ("Line-Business"
        writes Line Business; CodeRabbit on #265)."""
        return [
            m.span()
            for n in (app, *APP_ALIASES.get(app.casefold(), ()))
            for m in re.finditer(
                r"(?<!\w)" + r"[\s-]+".join(map(re.escape, n.split())) + r"(?!\w)",
                text,
                re.IGNORECASE,
            )
        ]

    def _written_as_name(self, text: str, app: str) -> bool:
        """True when the words write the app with a capital at a mention of its own, never one
        inside a longer app's name ("Line" in "Line Business" names no Line; CodeRabbit on
        #265), however the export spells the app."""
        longer = [
            sp
            for other in self.channels()
            if other.casefold() != app.casefold()
            for sp in self._app_mentions(text, other)
        ]
        return any(
            text[st].isupper()
            and not any(a <= st and en <= b and (a, b) != (st, en) for a, b in longer)
            for st, en in self._app_mentions(text, app)
        )

    def _longest_mentions(self, text: str, apps: list[str]) -> list[str]:
        """The apps less any whose every mention sits inside a longer named app's mention:
        "Facebook Messenger" names one app, not Facebook beside it, while "Facebook and
        Facebook Messenger" keeps both (CodeRabbit on #265). An app found but never written
        literally is kept."""
        spans = {a: self._app_mentions(text, a) for a in apps}

        def inside(st: int, en: int, app: str) -> bool:
            return any(
                a <= st and en <= b and (a, b) != (st, en)
                for other in apps
                if other != app
                for a, b in spans[other]
            )

        return [a for a in apps if not spans[a] or not all(inside(*sp, a) for sp in spans[a])]

    def _call_app(self, claim_text: str, channels: list[str]) -> str:
        """The one app the claim names for a call ("a Signal call"), which any app the
        proposal names must be. A call on no named app, or on two, is refused: the words
        alone never pick the app."""
        if _CALL_KIND_RE.search(_unquoted(_nfc(claim_text))):
            # "a Telegram video call": the call log keeps no kind, so any call would match
            raise Reject("the claim names a kind of call the call log does not record")
        named = self._named_apps(claim_text)
        if (
            not named
            and NATIVE_CALL_APP in self.channels()
            and (_writes_a_number(claim_text) or self._names_a_number(claim_text))
            # "a Signal call" on a case with no Signal is no call-log call (Codex on #169)
            and not _names_an_app_off_the_case(_unquoted(_nfc(claim_text)))
        ):
            # "placed an outgoing telephone call to (919) 567-7484": the phone's call log (R1).
            # _call_parties then takes only numbers as the other party.
            named = [NATIVE_CALL_APP]
        if len(named) != 1:
            raise Reject(f"the claim names {len(named)} apps for the call, not one")
        (app,) = named
        if any(c not in (CALL_CHANNEL, app) for c in channels):
            raise Reject(f"the proposal's channels are not the claim's {app!r} call")
        return app

    def _identifier_spans(self, bare: str, app: str) -> list[tuple[str, int, int]]:
        """Each identifier of an account on `app` that the words outside quotes write, with its
        span. An identifier of six or more characters is read wherever it stands; a shorter one
        ("lena") only right after an id label ("username lena"), so an ordinary word of the
        claim never becomes a party. `_call_parties` and `_party_tokens` read the same ones, so
        an id the clause holds is always looked up (CodeRabbit on #263)."""
        ids = {
            a.identifier.strip()
            for a in self.data.accounts.values()
            if a.app == app and a.identifier.strip() and not re.search(r"\s", a.identifier.strip())
        }
        out: set[tuple[str, int, int]] = set()
        # Only an id the words hold, as written (its case kept), is searched for, with patterns
        # compiled once per id: a case may hold thousands (Claude review on #263).
        for i in sorted(x for x in ids if x in bare):
            for pattern in _identifier_patterns(i):
                out.update((i, *m.span(1)) for m in pattern.finditer(bare))
        return sorted(out, key=lambda t: (t[0], t[1]))  # by identifier, then place

    def _call_parties(
        self, claim: Claim, device_ids: list[str], app: str, *, phone_is_side: bool = False
    ) -> tuple[list[str], list[str], list[str]]:
        """The parties of a call the claim describes, read from its own words: each person
        the expert created whom it names, and each number, identifier or quoted display name
        it writes, on the claim's one app. Each must be exactly one person or one account,
        and plainly a party (no possessive, role word or second clause: Baker Eval on #164);
        if any is not, or the claim names none, nothing is filled. The phone the call was on
        ("the TARGET PHONE") is no party: it scopes the search, and the third list is that
        phone's device when the claim writes exactly one and the model gave none."""
        text = _nfc(claim.text)
        bare = _unquoted(text)
        joiner = _CLAUSE_JOINER_RE.search(bare)
        if joiner:
            raise Reject(f"the claim joins another clause ({joiner.group(0)!r}) to the call")
        spans: list[tuple[int, int]] = []  # where each party is written
        people: set[str] = set()
        for pid, found in self._person_spans(bare).items():
            if found:
                people.add(pid)
                spans += found
        written: list[str] = []
        numbers: list[str] = []
        for m in _PHONE_RE.finditer(bare):
            if phone_digits(m.group(0).strip(" .,-")) is not None:
                written.append(m.group(0).strip(" .,-"))
                numbers.append(m.group(0).strip(" .,-"))
                spans.append(m.span())
        for ident, start, end in self._numbers_named(bare):
            # "the BURNER called ...": the number or id the expert named, never a person. A
            # number named as bare digits or a WhatsApp id is read as the number, so the call
            # log's guard and lookup below take it as they take one written (Codex on #211).
            d = self._named_number(ident)
            written.append(f"+{d}" if d is not None else ident)
            spans.append((start, end))
        for m in _QUOTE_SPAN_RE.finditer(_flat(text)):
            if m.group(0)[1:-1].strip():
                # '"This Is DFIRTwo," user ID ...': a comma before the closing mark is the
                # claim's punctuation, not the name's.
                written.append(m.group(0)[1:-1].strip().removesuffix(",").strip())
                spans.append(m.span())
        for i, start, end in self._identifier_spans(bare, app):
            written.append(i)
            spans.append((start, end))
        for start, end in spans:
            if _NOT_A_PARTY_AFTER.match(bare, end) or _NOT_A_PARTY_BEFORE.search(bare[:start]):
                raise Reject(f"{text[start:end]!r} may not be a party to the call")
        # A handle, address or long number the case does not know is a party code cannot
        # read, so nothing is filled: "a Telegram call to @unknownuser" (Codex on #164).
        for m in _UNREAD_PARTY_RE.finditer(bare):
            if not any(s <= m.start() and m.end() <= e for s, e in spans):
                raise Reject(f"{m.group(0)!r} is not one account the call could be with")
        if app == NATIVE_CALL_APP and (people or any(phone_digits(w) is None for w in written)):
            # The call log by number only: a name or a display name with no app is refused (R1).
            raise Reject("a call on no named app is read only with a phone number as its party")
        accounts: set[str] = set()
        groups: list[set[Key]] = []  # the accounts each party is, merged where they share one
        for words in dict.fromkeys(written):
            person = self._person_named(words)
            acc = _Account(as_written=words, app=app)
            if person is not None:
                # A name an account on the app also carries may be that account, which no one
                # has linked to the person: 'the Telegram user "Marcus Reyes"' (Codex on #164).
                try:
                    shared = self._accounts_named(acc, device_ids, claim.text, one=False)
                except Reject:
                    shared = {""}
                if shared:
                    raise Reject(f"{words!r} names a person and an account on {app}")
                people.add(person)
                continue
            try:
                found = self._accounts(acc, device_ids, claim.text)
            except Reject:
                found = self._accounts_named(acc, device_ids, claim.text)
            keys = {self.data.accounts[a].key for a in found}
            number = phone_digits(words)
            one_number = number is not None and all(
                _same_number(number, self.data.accounts[a]) for a in found
            )
            if not keys or (len(keys) != 1 and not one_number):
                raise Reject(f"{words!r} on {app} is not one account the call could be with")
            accounts |= found
            groups = [g for g in groups if not g & keys] + [
                keys.union(*(g for g in groups if g & keys))
            ]
        if len(groups) > 1:
            # The checks read every account id as one party, either of them (Codex on #164).
            raise Reject("the claim writes two parties as accounts; a check reads them as one")
        if not people and not accounts:
            raise Reject("the claim names no party for the call")
        # Both sides, or the phone and one account ("(919) 888-7386 called the TARGET PHONE"):
        # a person alone may be the phone's own side, with the other side a name code cannot
        # read ("On the TARGET PHONE, PETROV called Jonathan"; Codex on #164).
        written = self._written_phones(bare)
        phone = sorted(written) if not device_ids and len(written) == 1 else []
        # The phone counts beside a person only where the call's plain clause makes the phone
        # itself one side ("the TARGET PHONE had eight Telegram calls with REYES", `call_form`).
        sides = (
            len(people)
            + bool(accounts)
            + bool((device_ids or phone) and (not people or phone_is_side))
        )
        if sides < 2:
            raise Reject("the claim names one side of the call; code reads both or none")
        return sorted(people), sorted(accounts), phone

    def _party_tokens(self, claim_text: str, app: str) -> tuple[str, dict[int, tuple[str, str]]]:
        """The claim's words outside quotes, with each party it writes as `_call_parties` reads
        them (a phone, a person, a number or a name the expert gave one, a quoted name, an
        identifier on the app) replaced by a token of the same length, and each token's start
        -> (kind, words): kind "phone" (a device id), "person" (a person id) or "acct". Raises
        Reject where two such readings overlap: the words are not plainly one party."""
        text = _flat(_nfc(claim_text))
        bare = _unquoted(text)
        spans: list[tuple[int, int, str, str]] = [
            (st, en, "phone", did) for did, st, en in self._phone_spans(bare)
        ]
        for pid, found in self._person_spans(bare).items():
            spans += [(st, en, "person", pid) for st, en in found]
        for m in _PHONE_RE.finditer(bare):
            words = m.group(0).strip(" .,-")
            if phone_digits(words) is not None:
                st = m.start() + m.group(0).index(words)
                spans.append((st, st + len(words), "acct", words))
        spans += [(st, en, "acct", ident) for ident, st, en in self._numbers_named(bare)]
        for m in _QUOTE_SPAN_RE.finditer(text):
            if m.group(0)[1:-1].strip():
                spans.append((*m.span(), "acct", m.group(0)[1:-1].strip()))
        spans += [(st, en, "acct", i) for i, st, en in self._identifier_spans(bare, app)]
        tokens: dict[int, tuple[str, str]] = {}
        kinds: dict[tuple[int, int], set[str]] = {}
        for st, en, kind, value in spans:
            kinds.setdefault((st, en), set()).add(kind if kind == "acct" else f"{kind}:{value}")
        # "Reyes" inside "Marcus Reyes": one reading of one party, the outer one
        kinds = {
            (st, en): found
            for (st, en), found in kinds.items()
            if not any(
                s2 <= st and en <= e2 and (s2, e2) != (st, en) and f2 == found
                for (s2, e2), f2 in kinds.items()
            )
        }
        out = list(bare)
        for (st, en), found in sorted(kinds.items()):
            if len(found) != 1 or any(
                st < e2 and s2 < en and (s2, e2) != (st, en) for s2, e2 in kinds
            ):
                raise Reject(f"{text[st:en]!r} is not plainly one party")
            if en - st < 2:
                raise Reject(f"{text[st:en]!r} is too short to read as a party")
            out[st:en] = ["\x01", *(["\x03"] * (en - st - 2)), "\x02"]
            (one,) = found
            kind, _, value = one.partition(":") if one != "acct" else ("acct", "", text[st:en])
            tokens[st] = (kind, value)
        return "".join(out), tokens

    def call_form(self, claim: Claim, app: str) -> CallForm | None:
        """The claim's one call in a plain form (`_CALL_FORM_RE`), or None when its wording is
        not one: a denial, another clause, a kind of call, words before the clause other than
        its date, time and phone, or after it other than a length or its date and time, or a
        direction word the verb does not allow ("placed an incoming call", "received an
        outgoing call") all leave it unread. Code then reads no caller: a misread direction
        would contradict a true claim."""
        bare = _unquoted(_flat(_nfc(claim.text)))
        if _DENIAL_RE.search(bare) or _CLAUSE_JOINER_RE.search(bare) or _CALL_KIND_RE.search(bare):
            return None
        try:
            skeleton, tokens = self._party_tokens(claim.text, app)
        except Reject:
            return None
        m = _CALL_FORM_RE.match(skeleton.rstrip())
        if m is None:
            return None
        try:
            self._plain_prefix(claim.text, m.end("lead"))
        except Reject:
            return None
        verb = (m.group("placed") or m.group("got") or m.group("called") or m.group("had")).lower()
        np = m.group("np_to") or m.group("np_from") or m.group("np_with") or ""
        if not self._plain_call_noun(np, verb, app):
            return None
        b = tokens[m.start("b")]
        from_phone = None
        if m.group("via") is not None:
            # "SUBJECT-1 placed a call from the TARGET PHONE to ...": the phone is the one
            # searched, never a side, and the caller is read only when the person placing the
            # call is that phone's exact owner by confirmed stipulation (`_exact_owner`).
            via = tokens[m.start("via")]
            a = tokens[m.start("a")]
            if via[0] != "phone" or a[0] != "person" or b[0] == "phone":
                return None
            own = {x.id for x in self.data.accounts.values() if x.device_id == via[1]}
            if not own or self._exact_owner(own) != a[1]:
                return None
            from_phone = via[1]
        if m.group("desc") is not None:
            # "called the Instagram user ...": only the call's own app may name the side
            # (`_plain_call_noun`), and only for an account side, never a person.
            if b[0] != "acct" or not self._is_app_name(m.group("desc"), app):
                return None
        if m.group("shown") is not None and b[0] != "acct":
            # "from the party displayed as "iOS 15 Group"": the name the call log shows for an
            # account side, never a person or a phone. "displayed as" is plain naming, as
            # everywhere (`_RECORDS_SAY_RE`), so the clause reads as 'to "iOS 15 Group"' does
            return None
        tail = m.group("tail")
        one_account = False
        at_id = _CALL_ID_TAIL_RE.match(tail)
        if at_id is not None:
            if b[0] != "acct" or tokens[m.start("tail") + at_id.start("tok")][0] != "acct":
                return None
            tail, one_account = tail[at_id.end() :], True
            if "(" in tail or ")" in tail:
                return None  # an unbalanced bracket around the id: the clause is not plain
        if "\x01" in tail:
            return None  # another party after the clause
        tail = (
            _CALL_APP_TAIL_RE.sub("", tail, count=1)
            if self._names_app(_CALL_APP_TAIL_RE.match(tail), app)
            else tail
        )
        length = None
        if tail.strip(" ."):
            at = _CALL_LENGTH_TAIL_RE.match(tail)
            if at is not None:
                length = at.group("len")
            elif any(
                not (w in _PREFIX_WORDS or w in _MONTHS or w in _WEEKDAYS or w.isdigit())
                for w in _words(tail).split()
            ):
                return None
        caller = {"placed": "a", "made": "a", "called": "a", "received": "b", "missed": "b"}
        noun = _words(np).split()
        # "another call" states an earlier call as "a second call" does (Claude review on #279)
        ordinal = (
            bool(noun)
            and noun[0] == "another"
            or (len(noun) > 1 and noun[0] in _CALL_ARTICLES and noun[1] in _CALL_ORDINALS)
        )
        # "the contact displayed as" states a saved contact, "the number displayed as" that
        # the side is a phone number: no check reads either (Claude review on #279)
        shown = (m.group("shown") or "").split()
        return CallForm(
            a=tokens[m.start("a")],
            b=b,
            caller=caller.get(verb),
            missed=verb == "missed",
            length=length,
            one_account=one_account,
            from_phone=from_phone,
            # "the contact", "the number", "the caller" or "shown as": words no check reads,
            # so the caller row carries its own event (Claude review on #279)
            unread=ordinal
            or (
                bool(shown)
                and (
                    shown[0].casefold() in {"contact", "number", "caller"}
                    or "shown" in {w.casefold() for w in shown}
                )
            ),
        )

    @staticmethod
    def _names_app(m: re.Match[str] | None, app: str) -> bool:
        """True when a call clause's tail "on Telegram" names the call's own app."""
        return m is not None and (
            _words(m.group("app")) == _words(app)
            or LocalAssumptionFiller._is_app_name(m.group("app"), app)
        )

    @staticmethod
    def _is_app_name(words: str, app: str) -> bool:
        """True when the words are the call's own app's name or an alias of it ("Instagram")."""
        if app == NATIVE_CALL_APP:
            return False
        names = [app, *APP_ALIASES.get(app.casefold(), ())]
        return _words(words).strip() in {_words(n).strip() for n in names}

    @staticmethod
    def _plain_call_noun(np: str, verb: str, app: str) -> bool:
        """True when the words before "call" are only an article (or, for "had", a number), an
        ordinal after the article, the direction word the verb allows, the app's name and a
        phone word. An ordinal ("a second call") states an earlier call that no check reads:
        the caller is read for this call, and the ordinal's word keeps the claim's expert-only
        event (`_CALL_ORDINALS`)."""
        words = _words(np).split()
        if verb == "called":
            return not words
        if not words:
            return False
        head = words.pop(0)
        if verb == "had":
            if head not in ("a", "an") and _number(head) is None:
                return False
        elif head not in _CALL_ARTICLES:
            return False
        elif words and words[0] in _CALL_ORDINALS:
            words.pop(0)
        allowed = {"placed": "outgoing", "made": "outgoing", "received": "incoming"}
        allowed["missed"] = "incoming"
        if words and words[0] in ("outgoing", "incoming"):
            if allowed.get(verb) != words.pop(0):
                return False
        if words and words[-1] in _CALL_PHONE_WORDS:
            words.pop()
        if not words:
            return True
        return LocalAssumptionFiller._is_app_name(" ".join(words), app)

    def _phone_is_a_side(self, claim: Claim, app: str, device_ids: list[str]) -> bool:
        """True when the claim's call is in a plain form (`call_form`) with a phone as one side
        and a party that is no phone as the other: "the TARGET PHONE had eight Telegram calls
        with REYES". The phone is the one searched, or, with none given, the one the claim
        writes."""
        form = self.call_form(claim, app)
        if form is None:
            return False
        phones = [v for k, v in (form.a, form.b) if k == "phone"]
        if len(phones) != 1:
            return False
        written = self._written_phones(_unquoted(_nfc(claim.text)))
        return phones[0] in device_ids if device_ids else written == {phones[0]}

    def _add_caller(
        self, claim: Claim, out: list[Proposal], allowed_ids: set[str]
    ) -> list[Proposal]:
        """A claim that says who placed its one call ("the TARGET PHONE placed an outgoing call
        to (919) 555-0142", "(919) 555-0142 called the TARGET PHONE", "PETROV received a
        Telegram call from REYES") gets a caller assumption from code: the call's time range's
        parties, phone, app, length and window, with the side the claim's verb makes the
        caller as sent_by. Only the plain forms are read (`call_form`), each side must be one
        of the time range's parties (the phone written as a side is its exact owner by
        confirmed stipulation, `_exact_owner`), and both sides must be named. "missed" adds a
        core event assumption beside it: the call log does not reliably record whether an
        incoming call was answered, so only an expert can carry that part. A clause that states
        a part no check reads (an ordinal, "a second call"; "the contact displayed as") adds
        the unread event beside it, and gets no caller row when the event template is not
        allowed. Anything else keeps no caller, and rule 3e keeps a communication claim
        unproven."""
        if "caller" not in allowed_ids or any(p.template_id == "caller" for p in out):
            return out
        times = [
            p
            for p in out
            if p.template_id == "record_time"
            and isinstance(p.params, dict)
            and CALL_CHANNEL in p.params.get("channels", [])
            and not p.params.get("quoted_text")
        ]
        if len(times) != 1:
            return out
        rt = dict(times[0].params)
        try:
            made = self._caller_params(claim, rt)
        except Reject:
            return out
        if made is None:
            return out
        params, missed, unread = made
        if unread and "event" not in allowed_ids:
            return out  # "a second call": no caller row without the event an expert carries
        if params.get("device_ids") and not rt.get("device_ids"):
            # the claim's call is on the phone it writes as a side, so its time range searches
            # that phone too (`_caller_on_no_app`)
            rt["device_ids"] = list(params["device_ids"])
            out = [replace(p, params=dict(rt)) if p is times[0] else p for p in out]
        out = [*out, Proposal("caller", params, is_core=True, code_made=True)]
        if missed and "event" in allowed_ids:
            allowed = TEMPLATES["event"].allowed
            event = {k: v for k, v in params.items() if k in allowed}
            out.append(Proposal("event", event, is_core=True, code_made=True))
        if unread:  # beside a model's event too: that event carries only its own part
            # "a second call" states an earlier call no check reads ("the contact displayed
            # as", a saved contact), so the claim keeps a core event an expert carries whatever
            # `unread_words` makes of the wording (CodeRabbit on #279: "a second Talk and Text
            # call" with a tested length); the same event `_add_unread_event` would add. A
            # missed call keeps its own event beside it: whether the call was answered is no
            # unread part, so the testability sheet check still counts it (Claude review on
            # #279). Built from this call's own time row, never a model's event or another
            # assumption that comes first (Claude review on #279)
            out.append(self._unread_event([Proposal("record_time", rt)]))
        return out

    def _one_party(self, accounts: list[str]) -> bool:
        """The accounts are one party, as `_call_parties` reads one: one key, or one phone
        number held under several keys (ruling R6; Claude review on #263)."""
        accs = [self.data.accounts[x] for x in accounts]
        if len({a.key for a in accs}) == 1:
            return True
        for acc in accs:
            ident = acc.identifier.strip()
            jid = re.fullmatch(r"(\d{8,15})@s\.whatsapp\.net", ident)
            number = jid.group(1) if jid is not None else phone_digits(ident)
            if number is not None and all(_same_number(number, a) for a in accs):
                return True
        return False

    def _caller_params(
        self, claim: Claim, rt: dict[str, Any]
    ) -> tuple[dict[str, Any], bool, bool] | None:
        """The caller assumption's parameters, whether the call was missed and whether the
        clause states a part no check reads ("a second call"), from the claim's
        plain form and its call's time range `rt`; None when the claim says no caller. Raises
        Reject where the form's sides are not the time range's parties."""
        handles = list(rt.get("handles", []))
        channels = [c for c in rt.get("channels", []) if c != CALL_CHANNEL]
        if (got := self._caller_on_no_app(claim, rt, channels)) is not None:
            return got
        app = self._call_app(claim.text, channels)
        form = self.call_form(claim, app)
        if form is None or form.caller is None:
            return None
        device_ids = list(rt.get("device_ids", []))
        phones = [v for k, v in (form.a, form.b) if k == "phone"]
        if len(phones) > 1:
            return None
        if form.from_phone is not None and device_ids != [form.from_phone]:
            return None  # the time range searches another phone than the one the claim names
        people, accounts, _ = self._call_parties(claim, device_ids, app, phone_is_side=bool(phones))
        if form.one_account and not self._one_party(accounts):
            # The name and the id beside it are not one account. `_call_parties` already
            # refuses two accounts written as one side; this keeps the rule beside the caller
            # row too, so a change there cannot let one through.
            return None
        if handles and not rt.get("account_ids"):
            # The time range names the other side by its handle ("Marc R."), which
            # the checks resolve; the caller row keeps that handle, not code's own reading,
            # and only when it is the very handle the clause writes for that side.
            named = {tuple(_words(v).split()) for k, v in (form.a, form.b) if k == "acct"}
            if len(named) != 1 or {tuple(_words(h).split()) for h in handles} != named:
                return None
            accounts = []
        if set(people) != set(rt.get("person_ids", [])) or set(accounts) != set(
            rt.get("account_ids", [])
        ):
            return None  # the time range tests other parties than the clause names
        sides: dict[str, str] = {}
        for name, (kind, value) in (("a", form.a), ("b", form.b)):
            if kind == "phone":
                if device_ids != [value]:
                    return None
                own = {a.id for a in self.data.accounts.values() if a.device_id == value}
                owner = self._exact_owner(own) if own else None
                if owner is None:
                    return None  # the phone's side is no one person code can name
                sides[name] = owner
            elif kind == "person":
                sides[name] = value
            else:
                if not accounts and not handles:
                    return None
                sides[name] = "accounts"
        if sides["a"] == sides["b"]:
            return None
        persons = sorted({v for v in sides.values() if v != "accounts"})
        if set(rt.get("person_ids", [])) - set(persons) or (
            (accounts or handles) and "accounts" not in sides.values()
        ):
            return None  # a party of the time range is not a side of the clause
        if len(persons) + bool(accounts or handles) != 2:
            return None
        caller = sides[form.caller]
        if caller == "accounts" and handles:
            # sent_by names persons or accounts only; a handle side is resolved by the checks,
            # so code names a caller only when the caller is the other side, a person.
            return None
        if not self._same_length(claim, form, rt):
            return None
        params: dict[str, Any] = {
            "person_ids": persons,
            "sent_by": sorted(accounts) if caller == "accounts" else [caller],
            "window": rt["window"],
            # the claim's app always scopes the caller, even when the proposal wrote only
            # "call": a call on another app is never the claim's call
            "channels": sorted({CALL_CHANNEL, app}),
        }
        if accounts:
            params["account_ids"] = sorted(accounts)
        if handles:
            params["handles"] = handles
        if device_ids:
            params["device_ids"] = device_ids
        if rt.get("duration_s"):
            params["duration_s"] = rt["duration_s"]
        return params, form.missed, form.unread

    @staticmethod
    def _same_length(claim: Claim, form: CallForm, rt: dict[str, Any]) -> bool:
        """Whether the time range tests the very length the call's clause states, or neither has
        one."""
        tested = rt.get("duration_s")
        if tested and tuple(tested) == ANSWERED_S and not form.length and answered_call(claim.text):
            tested = None  # "answered" is no length the clause states (filler 26)
        if bool(form.length) != bool(tested):
            return False  # a length the time range does not test, or one the claim does not state
        return not form.length or duration_range(form.length, claim.text) == tuple(tested or ())

    def _may_hold_another_account(self, person: str) -> bool:
        """Whether an account no confirmed link ties to the person shows their name or ends in
        the ten digits of an account that is theirs: a call on no named app may be that
        account's, and no one has said it is theirs. It holds, never ties, so it reads any
        ten digits."""

        def ending(identifier: str) -> str:
            digits = re.sub(r"\D", "", identifier)
            return digits[-10:] if len(digits) >= 10 else ""

        keys = person_party(self.data, person).keys
        ours = {ending(a.identifier) for a in self.data.accounts.values() if a.key in keys} - {""}
        others = [a for a in self.data.accounts.values() if a.key not in keys]
        shown = {_nfc(a.display_name.strip()) for a in others if a.display_name}
        return any(ending(a.identifier) in ours for a in others) or any(
            self._person_named(name) == person for name in sorted(shown)
        )

    def _caller_on_no_app(
        self, claim: Claim, rt: dict[str, Any], channels: list[str]
    ) -> tuple[dict[str, Any], bool, bool] | None:
        """`_caller_params` for a call the claim puts on no app whose other side is a person the
        expert named or a display name ("the TARGET PHONE received a call from SUBJECT-4"), or
        None when it is not one. Such a call may be on any app, so the caller row reads every
        app's calls, as its time range does. The one phone the claim writes or the range searches
        is its exact owner's (`_phone_owner`), who must be a side; the other side is a person, or
        a display name that the checks resolve to one account (`resolve_handle`), which the row
        then names by its accounts, unless another the case gives that name (`Party.also`) is on
        a call. A person who may hold another account too
        (`_may_hold_another_account`) is not read. A phone number keeps its own
        reading (`_call_app`: the phone's call log)."""
        bare = _unquoted(_nfc(claim.text))
        if channels or self._named_apps(claim.text) or _names_an_app_off_the_case(bare):
            return None
        form = self.call_form(claim, "")
        written = sorted(self._written_phones(bare))
        device_ids = list(rt.get("device_ids", [])) or written
        if form is None or form.caller is None or form.one_account or len(device_ids) > 1:
            return None
        if written and device_ids != written:
            return None  # the time range searches another phone than the one the claim names
        owner = self._phone_owner(device_ids[0]) if device_ids else None
        handles = list(rt.get("handles", []))
        sides: list[str] = []
        accounts: list[str] = []
        for kind, value in (form.a, form.b):
            if kind == "phone":
                if [value] != device_ids or owner is None:
                    return None
                sides.append(owner)
            elif kind == "person":
                if value != owner and self._may_hold_another_account(value):
                    return None
                sides.append(value)
            else:
                if len(handles) != 1 or _words(handles[0]).split() != _words(value).split():
                    return None  # not the display name the time range names
                if self._person_named(handles[0]) is not None:
                    return None
                shown = resolve_handle(self.data, handles[0], None)
                if len(shown.keys) != 1:
                    return None
                if calls_for_accounts(self.data, self.data.account_ids(shown.also)):
                    return None  # the call may be on another account of that name
                accounts = sorted(self.data.account_ids(shown.keys))
                sides.append("accounts")
        persons = sorted(set(sides) - {"accounts"})
        if len(set(sides)) != 2 or bool(accounts) != bool(handles):
            return None
        if device_ids and owner not in persons:
            return None
        if set(persons) - {owner} != set(rt.get("person_ids", [])) - {owner}:
            return None  # the time range tests other parties than the clause names
        if rt.get("account_ids") or not self._same_length(claim, form, rt):
            return None
        caller = sides[0] if form.caller == "a" else sides[1]
        params: dict[str, Any] = {
            "person_ids": persons,
            "sent_by": accounts if caller == "accounts" else [caller],
            "window": rt["window"],
            "channels": [CALL_CHANNEL],
        }
        if device_ids:
            params["device_ids"] = device_ids
        if accounts:
            params["account_ids"] = accounts
        if rt.get("duration_s"):
            params["duration_s"] = rt["duration_s"]
        return params, form.missed, form.unread

    def _absence_parties(
        self,
        claim: Claim,
        params: dict[str, Any],
        device_ids: list[str],
        para: str = "",
        given: tuple[list[str], list[str]] | None = None,
    ) -> list[str]:
        """The two sides of "no contact" read from the claim when the model named none: the
        one phone it writes, as its owner by confirmed stipulation when that person is exactly
        the phone's own accounts, and one other party, a person the expert created, a phone
        number (every account on the phone's sources whose identifier is that number, on the
        apps the proposal names, or on any app when it names none) or an address on the app
        the claim names (every account there with that identifier). Returns the device ids.
        Raises Reject when either side is not exactly one.

        `given` is the model's one party, (people, accounts), when it named the phone as the
        other side (`_phone_as_party`): it must be the party the claim's words give, the same
        person, or accounts with the same number or address."""
        bare = _unquoted(_nfc(claim.text))
        if bare != _nfc(claim.text):
            # 'no "urgent" iMessages with X': quoted words narrow the scope (a topic, a kind),
            # which the absence check, reading every record between the sides, cannot keep;
            # the words below are read with quotes blanked, so they would pass unread
            # (CodeRabbit on #289)
            raise Reject("no contact: the claim quotes words the absence check cannot read")
        phones = sorted(set(device_ids) or self._written_phones(bare))
        if len(phones) != 1:
            raise Reject("no contact: the claim writes no one phone for its side")
        owner = self._phone_owner(phones[0])
        if owner is None:
            raise Reject("no contact: the phone's side is no one person code can name")
        people: set[str] = set()
        spans: list[tuple[int, int]] = []
        for pid, found in self._person_spans(bare).items():
            if pid != owner and found:
                people.add(pid)
                spans += found
        # An address ("kay@example.org") is read whole, before any number in it.
        addresses: set[str] = set()
        for m in _ADDRESS_PARTY_RE.finditer(bare):
            addresses.add(m.group(0).casefold())
            spans.append(m.span())
        unaddressed = _ADDRESS_PARTY_RE.sub(lambda m: " " * len(m.group(0)), bare)
        numbers: set[str] = set()
        for m in _PHONE_RE.finditer(unaddressed):
            if (d := phone_digits(m.group(0).strip(" .,-"))) is not None:
                numbers.add(d)
                spans.append(m.span())
        for ident, start, end in self._numbers_named(bare):
            # "had no contact with the BURNER": the number the expert named. A name for an id
            # that is no number is no party code reads here.
            if (d := self._named_number(ident)) is None:
                raise Reject(f"no contact: {bare[start:end]!r} names an id, not a number")
            numbers.add(d)
            spans.append((start, end))
        # "On May 7, 2023, ... after 10:00 a.m. EDT": the part of the stated day is the range's
        # own words (stated_part_day reads it), not another clause or a word beyond contact.
        part_day = []
        if stated_part_day(claim.text, para) is not None:
            part_day = [m.span() for m in _PART_DAY_RE.finditer(bare)]
        unjoined = bare
        for start, end in part_day:
            unjoined = unjoined[:start] + " " * (end - start) + unjoined[end:]
        if joiner := self._absence_joiner(unjoined):
            # "never communicated with SMITH while REYES was abroad" (Codex on #169)
            raise Reject(f"no contact: the claim joins another clause ({joiner!r})")
        for start, end in spans:
            # "REYES's assistant" or "a friend of REYES" is not REYES (Codex on #169).
            if _NOT_A_PARTY_AFTER.match(bare, end) or _NOT_A_PARTY_BEFORE.search(bare[:start]):
                raise Reject(f"no contact: {bare[start:end]!r} may not be the other party")
        if len(people) + len(numbers) + len(addresses) != 1 or _UNREAD_PARTY_RE.search(
            _PHONE_RE.sub(" ", unaddressed) if numbers else unaddressed
        ):
            raise Reject("no contact: the claim does not write exactly one other party")
        if given is not None and not self._given_is_read(given, people, numbers, addresses):
            # The model's party and the claim's words must be one party: code never picks
            # between them (a number the model wrote on one app is read on every app the
            # claim leaves open, so contact on another app is not missed).
            raise Reject("no contact: the model's party is not the one party the claim writes")
        # "never called X" says nothing of messages, whatever channels the model gave: the
        # absence check would search both, so a call-only claim is not filled (Codex on #169).
        # "No call history with X" is filled on the call channel alone, which the absence check
        # reads as every app's calls and no message (`calls_alone`); a verb or a side ("never
        # called X", "calls from X") is a direction the check does not read.
        call_scope = calls_alone(claim.text)
        # Read on the claim's whole text, quotes and all: 'no "calls" between X and Y' still
        # scopes calls, and with the quote blanked it would be read as contact of every kind
        # (CodeRabbit on #287).
        whole = _nfc(claim.text)
        if _CALL_WORD_RE.search(whole) and not call_scope:
            raise Reject("no contact by call: code reads no one-side or one-kind call scope")
        if _MESSAGE_WORD_RE.search(whole):
            raise Reject("no contact by message or by voice: code reads no one-kind scope")
        if _ONE_DIRECTION_RE.search(whole):
            # "never sent anything to REYES": the absence check reads both ways (Codex on #169)
            raise Reject("no contact one way: code reads no one-direction scope")
        # The phone's own name is no word for a channel: "the TARGET PHONE" says nothing of
        # the Phone app's calls, nor "the WHATSAPP PHONE" of WhatsApp.
        unnamed = list(bare)
        for _, start, end in self._phone_spans(bare):
            unnamed[start:end] = " " * (end - start)
        scope = "".join(unnamed)
        named = self._named_apps(scope)
        kept = []
        for app in params.get("channels", []):
            try:
                kept += self._channels(scope, [app])
            except Reject:
                pass  # named only inside the phone's name ("the TARGET PHONE" for Phone)
        if params.get("channels") and kept != params["channels"]:
            # the model's channel stands only on words the claim writes outside the phone's
            # name; otherwise the claim leaves every app open and code reads its scope below
            params.pop("channels")
            if kept:
                params["channels"] = kept
        if not named and _names_an_app_off_the_case(bare):
            # "never communicated by Signal" on a case with no Signal: the scope cannot be
            # kept, so code does not widen it to every app (Codex on #169).
            raise Reject("no contact: the claim names an app the case does not hold")
        if call_scope:
            # the call channel alone: every app's calls with the party, and no message
            params["channels"] = [CALL_CHANNEL]
        # "did not exchange any iMessages with X": the service the case stores on the app that
        # holds iMessage and SMS together is the absence's one scope (`_service_scope`)
        services = not call_scope and bool(self._service_scope(self._service_bare(claim.text)))
        if self._absence_leftover(bare, phones[0], [*spans, *part_day], call_scope, services):
            # "never communicated with REYES about narcotics": a topic, or any word beyond
            # plain contact, is a scope the absence check cannot keep (Codex on #169).
            raise Reject("no contact: the claim says more than plain contact code can check")
        if not params.get("channels"):
            # "never communicated by Signal with X" is no contact on Signal only: the scope
            # comes from the claim's own words (Codex on #169).
            if named:
                params["channels"] = named
            elif self._message_apps(scope) != []:
                # "texted" or "by SMS" may be SMS or iMessage, and a phone app may hold calls
                raise Reject("no contact by text: code reads no phone-message scope")
        if swap := self._as_services(claim.text, params.get("channels", [])):
            # "did not exchange any iMessages with X": the iMessage service the case stores on
            # the app that holds iMessage and SMS together (`_service_scope`)
            params["channels"] = swap
        for app in params.get("channels", []):
            # "never communicated by iMessage": iOS "Native Messages" holds SMS too, so an
            # absence there would fail on messages the claim does not name.
            said = [w for w in APP_ALIASES.get(app.casefold(), ()) if _has_alias(claim.text, w)]
            if app.casefold() in WIDER_APPS and said:
                shown = _as_written(claim.text, said[0])
                raise Reject(
                    f"{app!r} holds more than the claim's {shown!r} names, so no absence is"
                    " read on it"
                )
        mine = person_party(self.data, owner).keys
        params["device_ids"] = phones
        if people:
            (other,) = people
            if person_party(self.data, other).keys & mine:
                raise Reject("no contact: the other party holds an account of the phone's own")
            params["person_ids"] = sorted({owner, *people})
            return phones
        sources = set(self.data.sources_for(phones))
        apps = {c.casefold() for c in params.get("channels", []) if c != CALL_CHANNEL}
        if apps & _SERVICE_KINDS:
            # a service the claim names is on the app that holds it (`_service_scope`)
            apps |= {a.casefold() for a in self._phone_message_apps() if a.casefold() in WIDER_APPS}
        if addresses:
            (address,) = addresses
            if not apps:
                # An address alone never picks the app it is an account on.
                raise Reject("no contact: the claim writes an address but names no app")
            found = {
                a.id
                for a in self.data.accounts.values()
                if a.source_id in sources
                and a.app.casefold() in apps
                and a.identifier.strip().casefold() == address
            }
        else:
            (number,) = numbers
            found = {
                a.id
                for a in self.data.accounts.values()
                if a.source_id in sources
                and (not apps or a.app.casefold() in apps)
                and _same_number(number, a)
            }
        if not found:
            raise Reject("no contact: the party is on no account on the phone")
        if any(self.data.accounts[a].key in mine for a in found):
            # "no contact between the TARGET PHONE and (its own number)": one side, not two.
            raise Reject("no contact: the other party is one of the phone's own accounts")
        params["person_ids"] = [owner]
        params["account_ids"] = sorted(found)
        return phones

    def _given_is_read(
        self,
        given: tuple[list[str], list[str]],
        people: set[str],
        numbers: set[str],
        addresses: set[str],
    ) -> bool:
        """True when the model's one party is the one party the claim's words give: the same
        person, or accounts whose identifiers are all the number or address the claim writes."""
        given_people, given_accounts = given
        if given_people:
            return not given_accounts and set(given_people) == people
        accs = [self.data.accounts.get(a) for a in given_accounts]
        if not accs or None in accs or people:
            return False
        if numbers:
            (number,) = numbers
            return all(_same_number(number, a) for a in accs if a is not None)
        (address,) = addresses
        return all(a.identifier.strip().casefold() == address for a in accs if a is not None)

    def _phone_owner(self, device: str) -> str | None:
        """The phone's exact owner by confirmed stipulation (`_exact_owner`), or None."""
        own = {a.id for a in self.data.accounts.values() if a.device_id == device}
        return self._exact_owner(own) if own else None

    def _phone_as_party(
        self, claim: Claim, params: dict[str, Any], device_ids: list[str], para: str
    ) -> list[str]:
        """No contact with the phone as a side ("There was no contact between the TARGET PHONE
        and (212) 555-0144"): the model named the phone and one other party. The phone the
        claim writes as a side stands for that phone's own accounts on it, never for whoever
        held it: its exact owner by confirmed stipulation, a person whose accounts are exactly
        the phone's own (`_exact_owner`), so the check searches those accounts and no other.
        Code reads both sides from the claim's words as when the model named none
        (`_absence_parties`), and the model's party must be the one the claim writes. Exactly
        one phone, written in the claim itself. Returns the device ids; raises Reject
        otherwise, and the claim stays untested."""
        bare = _unquoted(_nfc(claim.text))
        written = self._written_phones(bare)
        if len(written) != 1 or (device_ids and set(device_ids) != written):
            raise Reject("no contact: the claim does not write exactly one phone as a side")
        given = (list(params.pop("person_ids", [])), list(params.pop("account_ids", [])))
        return self._absence_parties(claim, params, sorted(written), para, given)

    def _names_a_recipient(self, bare: str) -> bool:
        """True when the words write a person the case knows, a phone number or a handle as
        the one the message went to: "REYES received ...", "a message to REYES". The phone
        itself ("the TARGET PHONE received") scopes the search and is no such party."""
        spans = [m.span() for m in _HANDLE_RE.finditer(bare)]
        spans += [
            m.span()
            for m in _PHONE_RE.finditer(bare)
            if phone_digits(m.group(0).strip(" .,-")) is not None
        ]
        spans += [(start, end) for _, start, end in self._numbers_named(bare)]
        for found in self._person_spans(bare).values():
            spans += found
        return any(
            _RECEIVED_AFTER_RE.match(bare, end) or _TO_BEFORE_RE.search(bare[:start])
            for start, end in spans
        )

    def _service_absence_plain(self, claim: Claim, p: Proposal) -> None:
        """Raises Reject when an absence on a phone message service, its sides given by the
        model or code, writes words the absence check cannot keep: a quote ('no "urgent"
        iMessages') or any word beyond plain contact once the sides' names, numbers, handles
        and addresses, the range's date and the phone are taken out ("no iMessages about the
        car"). On an app that holds both services the old reading refused these (WIDER_APPS);
        reading the service must not admit them (Claude review on #289)."""
        whole = _nfc(claim.text)
        bare = _unquoted(whole)
        if bare != whole:
            raise Reject("no contact: the claim quotes words the absence check cannot read")
        spans = [s for found in self._person_spans(bare).values() for s in found]
        for pattern in (_PHONE_DIGITS_RE, _HANDLE_RE, _ADDRESS_RE, _ADDRESS_PARTY_RE):
            spans += [m.span() for m in pattern.finditer(bare)]
        phones = list(p.params.get("device_ids") or ())
        if self._absence_leftover(bare, phones[0] if len(phones) == 1 else "", spans,
                                  services=True):  # fmt: skip
            raise Reject("no contact: the claim says more than plain contact code can check")

    def _absence_leftover(
        self,
        bare: str,
        phone: str,
        spans: list[tuple[int, int]],
        calls: bool = False,
        services: bool = False,
    ) -> bool:
        """True when the claim writes any word beyond plain no-contact wording, once the
        phone's name, the party, the range's date and the case's app names are taken out.
        With `calls` (a call-only absence, `calls_alone`) the words of a call log are plain
        too ("no call history with", "logged no calls with"); with `services` (an absence on
        the phone message services the claim names, `_service_scope`) the service's own words
        and "exchanged" (either way, which the absence check reads) are."""
        cut = [*spans, *_absence_range_dates(bare, spans)]
        months = [m.span() for m in _MONTH_YEAR_RE.finditer(bare)]
        if calls and len(months) == 1 and not _DATE_RE.search(bare):
            # "in January 2024": the window's one month, which `_window` reads and checks. Two
            # months, or a month beside a day ("on March 7, 2026 or in April 2026"), may be two
            # ranges the one window does not cover (CodeRabbit on #287).
            cut += months
        named = logged_names(self.conn)
        for did, sid, label in self.conn.execute(
            "SELECT id, source_id, label FROM devices WHERE id = ?", (phone,)
        ):
            for x in (did, sid, label, *named.get(did, [])):
                if x and name_key(x):
                    pat = r"(?<!\w)" + r"\s*".join(map(re.escape, name_key(x))) + r"(?!\w)"
                    cut += [m.span() for m in re.finditer(pat, bare, re.I)]
        kept = list(bare)
        for start, end in cut:
            kept[start:end] = " " * (end - start)
        apps = {w for app in self.channels() for w in re.findall(r"[a-z0-9]+", app.casefold())}
        words = re.findall(r"[^\W_]+", "".join(kept).casefold())
        plain = (
            _PLAIN_CONTACT_WORDS
            | (_CALL_LOG_WORDS if calls else frozenset())
            | (_SERVICE_ABSENCE_WORDS if services else frozenset())
        )
        return any(w not in plain and w not in apps for w in words)

    @staticmethod
    def _absence_joiner(bare: str) -> str | None:
        """A word joining another clause to a no-contact claim, a name in which may not be
        the other party. "before", "after", "since", "until" and "prior to" right before the
        range's date are the range's own words, not a clause."""
        if ";" in bare:
            return ";"
        for m in _CLAUSE_JOINER_RE.finditer(bare):
            word = m.group(0).casefold()
            if word in ("before", "after", "since", "until") and _DATE_RE.match(
                bare[m.end() :].lstrip()
            ):
                continue
            return m.group(0)
        return None

    def _open_range(self, claim: Claim, device_ids: list[str], para: str = "") -> Any:
        """The range of "no contact before May 1, 2023", "after", "since" or "never", run to
        the extraction's own edge: its first or last dated message or call on the phone
        (validation ruling R5). The range's words say so. Only a claim with no time of day and
        at most one plain date; "first" or "last" contact is refused."""
        text = _unquoted(_nfc(claim.text))
        if any(_has_word(text, w) for w in ("first", "last", "earliest", "latest")):
            raise Reject("the claim's range for no contact is not a plain stated range")
        if len(device_ids) != 1 or time_mentions(text) or _NUM_DATE_RE.search(text):
            raise Reject("an open range needs one phone and no time of day")
        dates = list(_DATE_RE.finditer(text))
        edges = self._record_edges(device_ids)
        if edges is None:
            raise Reject("the phone holds no dated record to run an open range to")
        if stray_zones(text):
            raise Reject("the claim names a time zone, which an open range does not read")
        # "never" states no date, so no zone moves its range (W27) and none is asked for
        doc_zone = self._document_zone(claim.paragraph_id) if dates else None
        tz = "UTC" if doc_zone in ("utc", "gmt") else self._phone_zone(device_ids)
        zone = ZoneInfo(tz)

        # From the first record to the last one, inclusive, so a full extraction spans it.
        first_utc, last_utc = edges
        first, last = first_utc.astimezone(zone), last_utc.astimezone(zone)
        span = f"{loose_time.FIRST_RECORD} ({first:%B} {first.day}, {first.year})"
        end_span = f"{loose_time.LAST_RECORD} ({last:%B} {last.day}, {last.year})"

        def window(start: datetime | None, end: datetime | None, raw: str) -> TimeWindow:
            """A range from a local midnight (start) or to one (end, exclusive); a missing
            end is the extraction's own."""
            for t in (start, end):
                if t is not None and doc_zone is not None:  # the phone keeps the document's zone
                    self._read_zone(doc_zone, t, t + timedelta(minutes=1), device_ids)
                elif t is not None:
                    self._refuse_another_clock(claim.paragraph_id, (t,), tz)
            lo = start.replace(tzinfo=zone).astimezone(UTC) if start else first_utc
            hi = (
                end.replace(tzinfo=zone).astimezone(UTC) - timedelta(microseconds=1)
                if end
                else last_utc
            )
            if hi < lo:
                raise Reject("the extraction holds no record on the open side of the date")
            return TimeWindow(start_utc=lo, end_utc=hi, tz=tz, raw=raw + _EDGE_NOTE)

        if not dates:
            if not _has_word(text, "never"):
                raise Reject("an open range needs 'never' or one stated date")
            return window(None, None, f"never: from {span} to {end_span}")
        if len(dates) != 1 or dates[0].group(5):
            raise Reject("an open range reads one stated day")
        m = dates[0]
        # A date with no year takes the one year the claim and its paragraph state, as
        # check_window reads it (Codex on #169).
        years = _stated_years(claim.text, para)
        y = int(m.group(3) or m.group(6) or 0) or (next(iter(years)) if len(years) == 1 else 0)
        try:
            day = datetime.combine(date(y, _MONTHS[m.group(1).lower()], int(m.group(2))), time())
        except ValueError:
            raise Reject("the open range's date is not a date") from None
        head = text[max(0, m.start() - 16) : m.start()]
        said = text[m.start() : m.end()].strip(" ,")
        if re.search(r"\bon\s+(?:or|and)\s+before\s+$", head, re.IGNORECASE):
            # "on or before March 12" takes in all of March 12 (Codex on #169)
            return window(None, day + timedelta(days=1), f"on or before {said}: from {span}")
        if re.search(r"\b(?:before|prior\s+to|until)\s+$", head, re.IGNORECASE):
            return window(None, day, f"before {said}: from {span}")
        if re.search(r"\bon\s+(?:or|and)\s+after\s+$|\bsince\s+$", head, re.IGNORECASE):
            return window(day, None, f"since {said}: to {end_span}")
        if re.search(r"\bafter\s+$", head, re.IGNORECASE):
            return window(day + timedelta(days=1), None, f"after {said}: to {end_span}")
        raise Reject("the claim's date is not the open end of a range")

    def _count_calls(self, claim: Claim, params: dict[str, Any]) -> None:
        """Make a count of calls ("the TARGET PHONE had four Viber calls with (919) 888-7386")
        countable (validation fill f): 'call' and the claim's one app go in the channels, and
        when the model named no party code reads them as for a call's time (`_call_parties`).
        The phone the claim writes is the other side through its owner by confirmed
        stipulation, only when that person is exactly the phone's own accounts. Raises Reject
        otherwise."""
        bare = _unquoted(_nfc(claim.text))
        if time_mentions(bare) and _ONE_CALL_RE.search(bare):
            # "two calls ..., including a call at about 9:00 p.m.": the time dates one call,
            # not the count's span, whoever proposed the count (Codex on #169)
            raise Reject("the claim's time dates one of the calls, not the count")
        channels = [c for c in params.get("channels", []) if c != CALL_CHANNEL]
        app = self._call_app(claim.text, channels)
        params["channels"] = sorted({CALL_CHANNEL, app}, key=str.lower)
        device_ids = list(params.get("device_ids", []))
        supplied = bool(
            params.get("person_ids") or params.get("account_ids") or params.get("handles")
        )
        if not supplied:
            people, accounts, phone = self._call_parties(
                claim, device_ids, app, phone_is_side=self._phone_is_a_side(claim, app, device_ids)
            )
            if phone and not device_ids:
                device_ids = phone
                params["device_ids"] = phone
            if people:
                params["person_ids"] = people
            if accounts:
                params["account_ids"] = accounts
        sides = len(params.get("person_ids", [])) + bool(
            params.get("account_ids") or params.get("handles")
        )
        if sides == 1 and len(device_ids) == 1:
            if supplied:
                # The model's one side: the claim's own words must make the phone the other
                # side and name that one side, as when code reads the parties ("REYES and
                # SMITH had two calls" on the phone is no call with its owner; Codex on #169).
                people, accounts, _ = self._call_parties(
                    claim,
                    device_ids,
                    app,
                    phone_is_side=self._phone_is_a_side(claim, app, device_ids),
                )
                if (
                    params.get("handles")
                    or sorted(params.get("person_ids", [])) != people
                    or sorted(params.get("account_ids", [])) != accounts
                ):
                    raise Reject("the model's party for the calls is not the claim's one party")
            own = {a.id for a in self.data.accounts.values() if a.device_id == device_ids[0]}
            owner = self._exact_owner(own) if own else None
            if owner is None or owner in params.get("person_ids", []):
                raise Reject("the phone's side of the calls is no one person code can name")
            params["person_ids"] = sorted({*params.get("person_ids", []), owner})

    def _app_named(self, claim_text: str, app: str) -> bool:
        """A phone app, or an app the claim names the way `_channels` requires."""
        if namespace(app) == "tel":
            return True
        try:
            self._channels(claim_text, [app])
        except Reject:
            return False
        return True

    def _window(
        self,
        claim_text: str,
        para: str,
        w: _Window,
        device_ids: list[str],
        template_id: str,
        quote: str = "",
        *,
        said_in: str = "",
    ) -> Any:
        if not _verbatim(w.as_written, claim_text):
            raise Reject("the window's words are not written in the claim")
        if year := unread_year(claim_text):
            raise Reject(year)
        if _times_one_act_from_another(claim_text):
            raise Reject(
                "the claim times one act from another, so its stated time is not this one's"
            )
        if _times_what_it_refers_to(claim_text):
            raise Reject(
                "the claim says what a message refers to, so its stated time may be that act's"
            )
        try:
            start = datetime.fromisoformat(w.start)
            end = datetime.fromisoformat(w.end)
        except ValueError:
            raise Reject("window start or end is not 'YYYY-MM-DDTHH:MM'") from None
        if start.tzinfo is not None or end.tzinfo is not None:
            raise Reject("window times must be wall-clock, without an offset")
        # The zone comes from the document's words, never the model's: "11:11 a.m. EDT" is
        # read in EDT even when the model says UTC, and check_window then holds the model's
        # times to the times written.
        zone = written_zone(w.as_written, claim_text)
        if zone is None and w.zone == "UTC":
            raise Reject("the range does not say UTC")
        if cut_from_longer(w.as_written, claim_text):
            # "7:58 p.m." from "at approximately 7:58 p.m.", "2:06" from "between 2:06 and
            # 2:22 p.m.", "10:00 a.m." from "after 10:00 a.m.", or words only in quotes: the
            # model's words are not the claim's range, so `_stated` reads the claim instead.
            raise Reject("the window's words are cut from a longer range the claim writes")
        if template_id in _OTHER_ACT_TEMPLATES and (
            time_of_another_act(w.as_written, claim_text, planned_only=template_id == "event")
        ):
            # "arranged by text to meet at 7 p.m. on Thursday, October 30, 2025": the meeting's
            # time, not when the texts were sent, so `_stated` reads the claim instead.
            raise Reject("the window's words are the time of another act the claim names")
        bare_words = _unquoted(w.as_written)
        if _ANY_TIME_RE.search(bare_words) and not (
            date_mentions(bare_words) or _NUM_DATE_RE.search(bare_words)
        ):
            # "between approximately 2:06 and 2:22 p.m." with no date: the model's ends are
            # held only to 15 minutes of the stated times, so code reads the claim's own range.
            raise Reject("the window's words give a time of day without its date")
        if template_id in TWO_SIDED_TEMPLATES and _OPEN_WORDS_RE.search(bare_words):
            # "after 10:00 a.m.", "before May 1, 2023", "beginning at 8 p.m.": the open end of a
            # count or an absence is read by code (R5, fill c), never taken from the model's
            # edge, which could leave out records the claim's words take in.
            raise Reject("an open range for a count or an absence is read by code, not the model")
        check_window(start, end, w.as_written, claim_text, para, template_id)
        if end - start >= timedelta(days=1) and _PART_OF_DAY_RE.search(_unquoted(claim_text)):
            # "In the early hours of November 2, 2025" with the model copying only "November 2,
            # 2025": the whole day would let an afternoon record pass a claim that narrowed it
            # (Greptile on #253), as stated_windows refuses it when code reads the date.
            raise Reject("the claim narrows the day to a part code does not read")
        tied = event_windows(claim_text, self._events())
        if tied and not any(t.start <= start and end <= t.end for t in tied):
            # "On March 22, 2026, the day after the RAID" with the RAID on March 20: the claim's
            # date and its tie are not one day, so a range on either tests half the claim, as
            # `_stated` refuses it when code reads the range (Codex on #210)
            raise Reject("the time range and the claim's tie to a defined event are not one day")
        # When the range's own words state one plain range, code's reading of them is the
        # range, not the model's arithmetic: "at about 11:50 p.m." is 11:42 to 11:58, never the
        # 11:50 to midnight a model may give and the 15 minutes check_window allows let pass.
        # A reading with a time of day always wins: the model's ends are held only to 15
        # minutes of the stated times, so "between approximately 2:02 and 5:07 p.m." is never
        # the 2:10 to 5:00 p.m. a model may give (narrower than the words for a count or an
        # absence), and the words are never cut from a longer range (above). A reading of
        # whole days wins only within those 15 minutes: further off, the words are part of the
        # range or open ("March 9, 2026" copied from "between March 9, 2026 and March 12,
        # 2026", "first made contact ... on March 12"), so code's reading of them is not the
        # claim's range, and the model's, held to the claim's dates by check_window, stands.
        # Read as written, "March 9, 2026" would search an absence on one day of four (Codex
        # on #211).
        plain = stated_windows(w.as_written, f"{claim_text}\n{para}")
        stated: tuple[datetime, ...] = ()
        if (
            plain is not None
            and len(plain) == 1
            and (plain[0].start, plain[0].end) != (start, end)
            and (
                plain[0].end - plain[0].start < _DAY
                or (
                    abs(plain[0].start - start) <= TIME_SLACK
                    and abs(plain[0].end - end) <= TIME_SLACK
                )
            )
        ):
            start, end, stated = plain[0].start, plain[0].end, plain[0].stated
            check_window(start, end, w.as_written, claim_text, para, template_id)
        elif plain is not None and len(plain) == 1:
            stated = plain[0].stated
        if _clock_time_of_another_act(
            claim_text, w.as_written, quote, self._names_written(claim_text)
        ):
            raise Reject(
                "the claim times one act from another, so its stated time is not this one's"
            )
        self._check_names(claim_text, template_id, "date")
        loose = loose_time.read(_unquoted(w.as_written))
        if loose is not None and loose.is_open and not loose.of_a_date:
            # "after 9 p.m. on March 12": its other end is the day's, never the model's (W17)
            if loose.kind == "after":
                end = datetime.combine(start.date(), time()) + _DAY
            else:
                start = datetime.combine((end - timedelta(minutes=1)).date(), time())
        window = self._zoned_window(
            zone,
            start,
            end,
            device_ids,
            w.as_written.strip(),
            stated,
            text=claim_text,
            said_in=said_in,
        )
        if loose is None or not loose.of_a_date:
            return window
        # "before March 12": it has no other end, so the range runs to the phone's own first or
        # last record (W17), or to the day beside the date when the phone holds none before it
        edges = self._record_edges(device_ids)
        lo, hi = window.start_utc, window.end_utc
        if loose.kind == "before":
            lo = min([hi - _DAY, *(edges[:1] if edges else ())])
        else:
            hi = max([lo + _DAY, *(edges[1:] if edges else ())])
        return window.model_copy(update={"start_utc": lo, "end_utc": hi})

    def _record_edges(self, device_ids: list[str]) -> tuple[datetime, datetime] | None:
        """The first and the last dated message or call on these phones (every phone of the case
        when none is named), or None when they hold none. A date no phone can have ends no range
        (core/usable_time.py). Embedded copies are left out, as the absence check's coverage
        leaves them out (Codex on #169)."""
        sources = json.dumps(self.data.sources_for(device_ids))
        times = [
            t if t.tzinfo else t.replace(tzinfo=UTC)
            for (ts,) in self.conn.execute(
                "SELECT ts_utc FROM messages m JOIN sources s ON s.id = m.source_id"  # noqa: S608  (constant SQL; values are bound)
                " WHERE source_id IN (SELECT value FROM json_each(?))"
                f" AND {usable_sql('ts_utc', 's.imported_at_utc')} AND {NOT_COPY}"
                " UNION ALL SELECT ts_utc FROM calls c JOIN sources s ON s.id = c.source_id"
                " WHERE source_id IN (SELECT value FROM json_each(?))"
                f" AND {usable_sql('ts_utc', 's.imported_at_utc')}",
                (sources, sources),
            )
            for t in (datetime.fromisoformat(ts.replace("Z", "+00:00")),)
        ]
        # The edges stay instants: a wall time in a repeated hour would shift them by the clock
        # change (Codex on #169).
        return (min(times).astimezone(UTC), max(times).astimezone(UTC)) if times else None

    def _zoned_window(
        self,
        zone: str | None,
        start: datetime,
        end: datetime,
        device_ids: list[str],
        raw: str,
        stated: tuple[datetime, ...] = (),
        *,
        text: str = "",
        said_in: str = "",
    ) -> Any:
        """The range in the zone `_read_zone` gives (the one beside its times, else one the
        claim's `text` names elsewhere, else the one the document of paragraph `said_in` states,
        else the phone's), with each end read as the one instant it
        is there. On the night the clocks go back, "1:59 a.m. EDT" in New York ends at 2:00
        a.m., which is EST: read as is, the minute would be 61 minutes (Codex on #150). Each
        time the words state (`StatedWindow.stated`) must be one instant there too: an
        approximate end can widen past a time the clocks skip or repeat."""
        if zone is None:
            zone = self._named_zone(text, start, end, device_ids) or self._document_zone(said_in)
        self._refuse_approximate(said_in)
        tz = self._read_zone(zone, start, end, device_ids)
        if zone is None:
            self._refuse_another_clock(said_in, (start, end - timedelta(minutes=1)), tz)
        fixed = WRITTEN_ZONES[" ".join(zone.split()).casefold()] if zone else None
        want = fixed if isinstance(fixed, timedelta) else None
        for t in stated:
            _instant(t, tz, want)
        try:
            return local_window(_instant(start, tz, want), _instant(end, tz, want), tz, raw)
        except ValueError as e:
            raise Reject(str(e)) from None

    def _own_accounts(self, words: str, app: str, claim_text: str) -> set[str]:
        """The phone's own accounts on the app when the words name exactly one phone ("TARGET
        PHONE" written as a Kik account) and the claim names the app; else none. Accounts
        the phone records as its own are observed, not an identity link."""
        try:
            device = self._device(words)
        except Reject:
            return set()
        if namespace(app) == "tel" or not self._app_named(claim_text, app):
            return set()
        want = app.strip().casefold()
        return {
            a.id
            for a in self.data.accounts.values()
            if a.device_id == device and a.app.casefold() == want
        }

    def _exact_owner(self, own_ids: set[str]) -> str | None:
        """The one person a confirmed stipulation makes owner of the phone these accounts are
        on, when that person's accounts are exactly the phone's own (no other phone, no link
        to an account elsewhere); else None."""
        devices = {self.data.accounts[a].device_id for a in own_ids}
        if len(devices) != 1 or None in devices:
            return None
        (device,) = devices
        return self._exact_owner_of(device)

    def _exact_owner_of(self, device: str) -> str | None:
        """The one person a confirmed stipulation makes owner of this phone, when that
        person's accounts are exactly the phone's own; else None. The one owner rule for
        `_exact_owner` and `_exactly_owned`."""
        owners = {
            pid
            for _, did, pid, status in self.data.stipulations
            if did == device and status == "confirmed"
        }
        if len(owners) != 1:
            return None
        (owner,) = owners
        phone = {a.key for a in self.data.accounts.values() if a.device_id == device}
        return owner if person_party(self.data, owner).keys == phone else None

    def _person_named(self, words: str) -> str | None:
        """The one person the expert created whom these words name, or None."""
        try:
            return self._person(words)
        except Reject:
            return None

    def _accounts_named(
        self, acc: _Account, device_ids: list[str], claim_text: str, *, one: bool = True
    ) -> set[str]:
        """The accounts on the model's app whose display name is exactly these words, when
        the app is a phone app or one the claim names. With `one`, they must be one account:
        a name on several accounts raises Reject, and so does one the case gives another account
        there by a saved contact or in other letters (`also_named`)."""
        if not self._app_named(claim_text, acc.app):
            return set()
        app, written = acc.app.strip().casefold(), _nfc(acc.as_written.strip())
        sources = set(self.data.sources_for(device_ids)) if device_ids else None
        hits = [
            a
            for a in self.data.accounts.values()
            if a.app.casefold() == app
            and (sources is None or a.source_id in sources)
            and a.display_name is not None
            and _nfc(a.display_name.strip()) == written
        ]
        ours = {a.key for a in hits}
        there = {
            a.key
            for a in self.data.accounts.values()
            if a.app.casefold() == app and (sources is None or a.source_id in sources)
        }
        also = {
            k: where
            for k, where in (also_named(self.data, written, ours) if one and hits else {}).items()
            if k in there
        }
        if one and len(ours) + len(also) > 1:
            # The claim may write which one, in brackets right after the name: 'to "ThisIs
            # DfirTwo" (live:.cid.5638f9306b7b8594)' (PAST-30 fill d). Only an exact identifier
            # of one of the named accounts picks it.
            flat = _nfc(claim_text)
            picked = [
                a
                for a in hits
                if re.search(
                    rf"{re.escape(written)}[\"”]?\s*\(\s*{re.escape(a.identifier.strip())}\s*\)",
                    flat,
                )
            ]
            if len({a.key for a in picked}) == 1:  # one account, on any phone (Codex on #169)
                return {a.id for a in picked}
            by_other = first_few([f"{fmt_key(k)} ({where})" for k, where in sorted(also.items())])
            raise Reject(
                f"{acc.as_written!r} is the name of {len(ours) + len(also)} {acc.app} accounts"
                + (f", also {by_other}" if also else "")
                + "; which one the claim means is not known"
            )
        return {a.id for a in hits}

    def _read_zone(
        self, zone: str | None, start: datetime, end: datetime, device_ids: list[str]
    ) -> str:
        """The zone a range's wall-clock times are read in. UTC when the document writes UTC
        or GMT beside the time. Otherwise the phone's zone, which must have the offset any
        zone the document writes means ("EDT" is UTC-04:00) at both ends of the range: a
        claim that says EST on a day New York was on EDT is refused, never read either way."""
        if zone is not None and zone.strip().upper() in ("UTC", "GMT"):
            return "UTC"
        tz = self._phone_zone(device_ids)
        if zone is None:
            return tz
        for t in (start, end - timedelta(minutes=1)):
            want = zone_offset(zone, t)
            got = t.replace(tzinfo=ZoneInfo(tz)).utcoffset()
            if want not in _offsets(t, tz).values():  # "1:30 a.m. EST" the night they go back
                raise Reject(
                    f"the claim gives the time in {zone} (UTC{_hm(want)}), but the phone's zone"
                    f" {tz} is at UTC{_hm(got)} then"
                )
        return tz

    def _named_zone(
        self, text: str, start: datetime, end: datetime, device_ids: list[str]
    ) -> str | None:
        """The zone the claim names away from its time ("at 9:07 p.m. on March 9, 2026,
        Eastern"), once it is known to be the phone's own at both ends of the range; None when
        the claim names none. Any other is refused: code cannot tell which time it belongs to,
        and the phone's zone is never read in its place (find I4)."""
        named = stray_zones(text)
        for z in named:
            known = " ".join(z.split()).casefold()
            if known not in WRITTEN_ZONES:
                raise StrayZone(f"the claim names a time zone code does not read ({z!r})")
            try:
                tz = self._read_zone(known, start, end, device_ids)
            except Reject as e:
                raise StrayZone(str(e)) from None
            if tz == "UTC":
                raise StrayZone(f"the claim names {z}, but not right beside its time")
        return " ".join(named[0].split()).casefold() if named else None

    def _document_zone(self, paragraph_id: str) -> str | None:
        """The one zone the claim's document states for all its times ("All times in this
        affidavit are in UTC", core/audit/document_zone.py), or None when it states none. A
        statement code does not read, or two zones, is refused: the claim is then never read in
        the phone's zone instead (find I5)."""
        if not paragraph_id:
            return None
        try:
            said = document_zone.of_paragraph(self.conn, paragraph_id)
        except document_zone.Unread as e:
            raise Reject(str(e)) from None
        return said.zone if said is not None else None

    def _refuse_approximate(self, paragraph_id: str) -> None:
        """A document that says its times are approximate makes "at 9:07 p.m." mean "about 9:07
        p.m.", which no check reads yet: no time of its claims is tested, one with its own zone
        beside it neither (overseer, 2026-12-31)."""
        try:
            document_zone.of_paragraph(self.conn, paragraph_id)
        except document_zone.Unread as e:
            if e.note == document_zone.APPROXIMATE:
                raise Reject(str(e)) from None

    def _refuse_another_clock(self, paragraph_id: str, at: tuple[datetime, ...], tz: str) -> None:
        """A time with no zone is read in the phone's, `tz`: not where the document says a phone
        was set to a zone with another clock at that time ("The phone was set to UTC.")."""
        for s in document_zone.phones_set(self.conn, paragraph_id):
            for t in at:
                if zone_offset(s.zone or "", t) not in _offsets(t, tz).values():
                    raise Reject(
                        f"the document says \u201c{document_zone.short(s.sentence)}\u201d, but"
                        f" Mabillon reads the phone in {tz}"
                    )

    def _phone_zone(self, device_ids: list[str]) -> str:
        rows = [(d, tz) for d, tz in device_zones(self.conn).items()
                if not device_ids or d in device_ids]  # fmt: skip
        changed = recorded_spans(self.conn)
        if any(tz is None and d in changed for d, tz in rows):
            # a claim that names no phone, in a case of several, might be read once it names one
            raise Reject(
                "the phones do not share one known time zone; name the phone"
                if not device_ids and len(rows) > 1
                else ZONE_CHANGED
            )
        zones = {resolve_zone(tz) for _d, tz in rows}
        if len(zones) != 1 or None in zones:
            raise Reject("the phones do not share one known time zone; name the phone")
        (tz,) = zones
        if zone_info(tz) is None:
            raise Reject(f"unknown phone time zone {tz!r}")
        return tz


_PHONE_RE = re.compile(r"\+?[\d\s().\-]{7,24}")
_MAIL_ADDRESS_RE = re.compile(r"(?<![\w.+@-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+(?![\w@-])")
# the North American form: "(919) 888-7386", "919-888-7386", "1-919-888-7386"
_NANP_RE = re.compile(r"(1[\s.\-]?)?(?:\((\d{3})\)\s?|(\d{3})[\s.\-])(\d{3})[\s.\-](\d{4})")


def _writes_a_number(text: str) -> bool:
    """True when the text, outside quoted words, writes a phone number `phone_digits` reads."""
    return any(
        phone_digits(m.group(0).strip(" .,-")) is not None
        for m in _PHONE_RE.finditer(_unquoted(_nfc(text)))
    )


def phone_digits(words: str) -> str | None:
    """A phone number as its digits with the country code, or None when the words are not
    plainly one. "+1 919-888-7386" is 19198887386. A number written in the North American form
    ("(919) 888-7386", "919-888-7386") takes country code 1. Other numbers without a "+",
    digits run together among them, are not read: their country is not written."""
    w = words.strip()
    if not _PHONE_RE.fullmatch(w):
        return None
    d = re.sub(r"\D", "", w)
    if w.startswith("+"):
        return d if 8 <= len(d) <= 15 else None
    m = _NANP_RE.fullmatch(w)
    if m is None:
        return None
    area, exchange, line = m.group(2) or m.group(3), m.group(4), m.group(5)
    if area[0] not in "23456789" or exchange[0] not in "23456789":
        return None
    return "1" + area + exchange + line


def _jid_number(ident: str, accounts: list[Account]) -> str | None:
    """Bare digits ("12125550199") are a phone number when an account on the app the claim
    names has exactly those digits as its WhatsApp id ("12125550199@s.whatsapp.net"): the id
    writes the number with its country code and no "+", so the words are that number, as
    WhatsApp writes it, and every account on the app with the same number is one party (ruling
    R6). Only the whole digits: "2125550199" is not "12125550199@s.whatsapp.net", and a group
    ("@g.us") or a linked id ("@lid") is no number."""
    if not re.fullmatch(r"\d{8,15}", ident):
        return None
    jid = f"{ident}@s.whatsapp.net"
    return ident if any(a.identifier.strip() == jid for a in accounts) else None


def ident_digits(identifier: str) -> str | None:
    """The phone number an account identifier plainly is, as `phone_digits` gives it, or a
    WhatsApp id's number ("12125550122@s.whatsapp.net" is 12125550122); else None. A user id
    that happens to be digits is never one."""
    if (d := phone_digits(identifier)) is not None:
        return d
    jid = re.fullmatch(r"(\d{8,15})@s\.whatsapp\.net", identifier.strip())
    return jid.group(1) if jid is not None else None


def _same_number(number: str, acc: Account) -> bool:
    """The account's identifier is this phone number: written with its country code ("+") or
    in the North American form, a WhatsApp id ("12125550122@s.whatsapp.net"), or bare digits
    on a phone app or the phone's call log. A user id that happens to be digits is never one.
    Accounts on one app whose identifiers are the same number are one party (ruling R6)."""
    ident = acc.identifier.strip()
    jid = re.fullmatch(r"(\d{8,15})@s\.whatsapp\.net", ident)  # a WhatsApp id is the number
    if jid is not None:
        return jid.group(1) == number
    bare = re.fullmatch(r"1?(\d{10})", ident)
    if bare is not None and (namespace(acc.app) == "tel" or acc.app == NATIVE_CALL_APP):
        # A phone's call log may store the number bare ("9195677484", "18285205789"); a user id
        # on another app that happens to be ten digits is never one.
        return number == "1" + bare.group(1)
    # "+1 919-888-7386", or the North American form "(919) 888-7386": `phone_digits` reads
    # nothing else, so a run of digits with no "+" (a user id) is never a number here.
    return phone_digits(ident) == number


def _validate_list(obj: dict[str, object]) -> list[dict[str, Any]]:
    try:
        return _FillOut.model_validate(obj).assumptions
    except ValidationError as e:
        raise BadModelOutput(f"wrong shape: {e.errors(include_url=False)}", None) from None


def create(
    conn: sqlite3.Connection,
    *,
    model: LocalModel | None = None,
    cloud: Any = None,
    cloud_model: Any = None,
) -> Callable[[Claim, list[Template]], list[Proposal]]:
    """The filler for core.audit.assumptions.create(conn, filler=...). Raises if the signed
    prompt or the model config is missing. `cloud` or `cloud_model` puts it on the case's
    cloud model (core/audit/_local_model.py open_cloud_run)."""
    template = load_prompt(PROMPT_FILE)
    # The per-call schema is fixed by the templates and channels the prompt lists, so the
    # empty schema records its shape for stored-output reuse.
    opened = open_job_run(
        conn,
        "assumptions",
        template,
        model=model,
        cloud=cloud,
        cloud_model=cloud_model,
        schema=fill_schema((), ()),
        code_version=FILLER_VERSION,
    )
    filler = LocalAssumptionFiller(opened.port, conn, template=template, recorder=opened.recorder)
    filler.model_runs = (opened.run,)
    return filler
