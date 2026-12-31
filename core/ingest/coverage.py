"""Read an import's coverage record and say, in plain words, what was read and what was not.

Every Cellebrite import writes one `source_coverage` row (core/schema.sql, `SourceCoverage` in
core/contracts.py). Its payload is described in docs/ingest/coverage.md. This module turns it
into a short summary for the case screen, the CLI and the report's limitations.

Each item is a list of segments. A segment marked quoted is text taken from the report itself
(a sheet or column name, a raw value); everything else is Mabillon's own words. Renderers pass
quoted segments through their quote helper, so the forbidden-word check can tell them apart.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from core.contracts import SourceCoverage
from core.usable_time import unusable_records

Level = Literal["attention", "info"]
Segment = tuple[str, bool]  # (text, quoted from the report)

KIND_WORDS = {
    "chats": "chat messages",
    "sms": "SMS and MMS messages",
    "calls": "calls",
    "contacts": "contacts",
    "accounts": "the phone's own accounts",
}
_RECORD_WORDS = {
    "chats": "messages",
    "sms": "messages",
    "calls": "calls",
    "contacts": "contacts",
    "accounts": "accounts",
}
_KEY_FIELD_WORDS = {
    "time": "time column, so its records have no time",
    "body": "message text column, so its messages have no text to cite",
    "from": "sender column, so senders are known only where direction says so",
    "name": "name column",
}
# Each phrase follows a count; its fields ({be}, {have}, {they}, ...: _fill) agree with it.
_SKIP_REASON_WORDS = {
    "no_values_in_known_columns": (
        "had values only in columns Mabillon does not read (for example a footer or a sub-heading)"
    ),
    "header_like_row": "held only column names (a second header row Mabillon could not join)",
    "account_without_identifier": "had no username or identifier",
    "same_id_as_an_earlier_record": (
        "repeated the record id of an earlier record (the same record listed twice); the "
        "earlier one was imported"
    ),
    "held_twice": (
        "repeated a message already imported: the same message id, or Google Messages' copy of "
        "a row in the phone's message store, with the same sender, direction, text, recipients, "
        "attachments (each by name, MIME type and file hash) and record state within two "
        "seconds. The first one was imported"
    ),
    "same_database_read_twice": (
        "repeated another row of the table in every value: LEAPP read one database twice, under "
        "two paths that name the same file (data/user/0/ and data/data/, or a rooted phone's "
        "Magisk mirror), and every row of the table was there that many times. One of each was "
        "imported"
    ),
    "same_as_an_sms_or_mms_message": (
        "{be} the same message{s} as {an}SMS or MMS message{s} already imported from the phone's "
        "message store (the same direction, text, other party and number of attachments within "
        "two seconds, each SMS or MMS matched once), so each was imported once"
    ),
}
_TIME_PROBLEM_WORDS = {
    "ambiguous_day_month": (
        "could be read day first or month first, and nothing in the report decides which, "
        "so no time was set. Re-import with the report's date order stated (month first or "
        "day first) to read {them}"
    ),
    "unparsed": "{be} not a date and time Mabillon recognises; kept as written, with no time",
    "date_only": "{be} a date with no time of day; kept as written, with no time",
    "two_digit_year": "{have} a two-digit year, which Mabillon does not guess; kept as written",
    "named_zone": (
        "name{s0} a time zone instead of a UTC offset; Mabillon does not apply zone names, so no "
        "UTC time was set"
    ),
    "numeric": "{be} a bare number, not a date; kept as written, with no time",
    "date_column_disagrees": (
        "{have} a date in the Date column that is not the date in the Time column (or is not a "
        "date), so Mabillon cannot tell which is right; kept as written, with no time"
    ),
    "written_twice": (
        "{be} written twice in one record with two different times, so Mabillon cannot tell "
        "which is right; both kept as written, with no time"
    ),
    "no_offset": (
        "{have} no UTC offset in the value, the column name or the report settings; kept as "
        "written, with no UTC time"
    ),
}


def _fill(template: str, count: int, **extra: str) -> str:
    one = count == 1
    return template.format(
        **extra,
        be="is" if one else "are",
        have="has" if one else "have",
        were="was" if one else "were",
        s0="s" if one else "",
        they="it" if one else "they",  # the subject: "so {they} {have} no direction"
        them="it" if one else "them",  # the object: "who sent {them}"
        each="" if one else "each ",
        do="does" if one else "do",
        a="a " if one else "",
        an="an " if one else "",
        s="" if one else "s",  # of a noun, as s0 is of a verb: "{a}message{s}"
    )


# A second column for one of these fields may hold a different value (a read time, a second
# text), so the expert must see that it was not read.
_KEY_DUPLICATE_FIELDS = {"ts", "ts_date", "ts_time", "body", "from", "to", "parties", "duration"}
# Counters whose rows lost information; each is something the expert must see.
_ATTENTION_COUNTERS = {
    "tagged_file_ids_repeated": (
        "File ids listed more than once in taggedFiles with different paths; attachments naming "
        "them were not linked to any file, so those files were not hashed"
    ),
    "calls_with_extra_parties_dropped": (
        "Calls listing more than one caller or callee, where only the first of each was kept"
    ),
    "messages_with_multiple_senders_first_kept": (
        "Messages listing more than one sender, where only the first was kept"
    ),
    "calls_party_unattributed": (
        "Calls naming a party without saying whether it called or was called (the party's "
        "account is kept, but the call names no caller or callee, so no check ties it to anyone)"
    ),
    "calls_with_no_party": (
        "Calls that name no party at all (no caller or callee), so no check ties them to anyone"
    ),
    "values_contradicting_field_date_format": (
        "Time values that can only be read the other way round from the date format their "
        "field name states (each was read as written; compare with the tool that made the report)"
    ),
    "values_contradicting_stated_date_order": (
        "Time values that can only be read the other way round from the date order stated at "
        "import (each was read as written; check the stated order)"
    ),
    "attachments_without_file_reference": (
        "Attachments the package names without pointing to a file inside it (no file hash)"
    ),
    "messages_owner_marks_disagree": (
        "Messages whose sender the package marks both as the phone owner and as not (in the "
        "record and its chat, or in the record and the phone's own accounts), imported with no "
        "direction and no sender or receiver (the package contradicts itself, so no side is "
        "guessed)"
    ),
    "messages_sides_written_twice": (
        "Messages that name, or may name, two different senders, or write one party's "
        "identifier, role or owner mark twice with two different values, imported with no "
        "direction and no sender or receiver"
    ),
    "calls_sides_written_twice": (
        "Outgoing calls that name, or may name, two different callers, or calls that write one "
        "party's identifier, role or owner mark twice with two different values, imported with no "
        "direction and no caller or callee"
    ),
    "messages_not_owner_mark_without_known_owner": (
        "Messages whose sender is marked not the phone owner on an app where the package names "
        "no owner (no account of the phone's and no party marked as the owner's), imported with "
        "no direction: a tool may mark every party it has not identified that way"
    ),
    "messages_app_notice_without_direction": (
        "Notices an app put in a chat itself (the tool names the sender 'System Message'), "
        "imported with no direction: no person sent them and the source does not say which way "
        "they went"
    ),
    "messages_direction_columns_disagree": (
        "Messages whose direction columns disagree (one says sent, another received), imported "
        "with no direction and no sender or receiver"
    ),
    "messages_direction_disagrees_with_owner_marks": (
        "Messages whose stated direction disagrees with the phone owner's marks (for example "
        "Status Sent on a message whose sender is not the owner), imported with no direction "
        "and no sender or receiver"
    ),
    "calls_owner_marks_disagree": (
        "Calls that mark the phone's owner on both sides, imported with no direction and no "
        "caller or callee"
    ),
    "calls_direction_disagrees_with_owner_marks": (
        "Calls whose stated direction disagrees with the phone owner's marks (for example an "
        "Incoming call whose caller is marked as the owner), imported with no direction and no "
        "caller or callee"
    ),
    "messages_not_shown_as_sent": (
        "Messages the file does not show as sent (a draft, one that failed or is pending, a state "
        "Mabillon does not know, an empty one, columns that disagree, or a table that does not "
        "say), imported with no direction and no sender"
    ),
    "messages_sender_also_receiver": (
        "Messages whose sender is also listed among their receivers, imported with no "
        "direction and no sender or receiver (the package contradicts itself on who sent them)"
    ),
    "messages_direction_only_in_status": (
        "Messages whose direction only the Status column states, with no owner mark saying the "
        "same, imported with no direction (on the public test phones Status Sent was written on "
        "messages the phone received)"
    ),
    "calls_one_party_both_sides": (
        "Calls naming one party as both caller and callee, imported with no direction and no "
        "caller or callee"
    ),
    "records_app_given_only_as_service_id": (
        "Messages and calls that name no app but give a service id (such as "
        "net.whatsapp.WhatsApp), imported under app unknown, so no check reads them as that app"
    ),
    "owner_marks_only_on_messages_held_twice": (
        "Accounts the package marks as the phone owner's only on a message held twice and not "
        "imported, so they are stored as not the owner's (the message kept does not say so)"
    ),
}
_INFO_COUNTERS = {
    "calls_direction_columns_disagree": (
        "Calls whose direction columns disagree (for example Direction Outgoing with Type "
        "Incoming, or Missed with Status Established), imported with no direction and no caller "
        "or callee; each "
        "disagreeing value is listed with the direction values not read"
    ),
    "incoming_calls_status_not_read": (
        "Incoming calls whose status or type Mabillon does not read as connected (for example "
        "Cancelled or Busy, or a column stating another direction), imported with no "
        "direction; each value is listed under the direction values not read"
    ),
    "incoming_calls_blocked_or_sent_elsewhere": (
        "Incoming calls the export marks blocked, sent to voicemail or answered on another "
        "device, imported with no direction (as LEAPP does), so no check reads who placed them"
    ),
    "accounts_only_on_messages_held_twice": (
        "Accounts named only by messages held twice and not imported, so not stored (each "
        "such message is listed as held twice, with the message kept)"
    ),
    "messages_held_twice_kept_in_another_chat": (
        "Messages held twice in two chats and imported once, in the chat that held them first; "
        "the other chat no longer shows them (each is listed as held twice)"
    ),
    "embedded_messages_imported": (
        "Forwarded or quoted messages carried inside other messages, imported as records of their "
        "own (not in the extraction's own message count)"
    ),
    "related_copies": (
        "Messages, calls, contacts and accounts the package holds a second time under another "
        "record's RelatedModels (Cellebrite's related items), not imported again"
    ),
    "related_copies_matching_a_record": (
        "Of those, copies that say what the record holding them says (text or duration, time, "
        "parties, record state and attachments; a copied chat's messages one to one)"
    ),
    "embedded_messages_already_imported": (
        "Forwarded or quoted messages carried inside other messages that the extraction also "
        "lists as records of their own (same model id), so imported once"
    ),
    "picture_entries_not_identifiers": (
        "Picture entries (profile pictures, contact photos) in accounts and contacts, not used "
        "as identifiers"
    ),
    "times_offset_from_report_settings": (
        "Times read with the report's fixed time zone setting, having no offset of their own"
    ),
    "times_offset_from_column_header": (
        "Times read with the offset in their column name, having no offset of their own"
    ),
    "direction_unknown": "Messages with no stated or derivable direction",
    "recipients_written_without_identifier": (
        "Messages whose To names no one Mabillon can read (only the phone owner's mark, with no "
        "number or name), stored with no receivers, so checks hold them open as to anyone"
    ),
    "threads_keyed_by_chat_record": (
        "Messages in chats with no id and no members, kept together as one thread per chat"
    ),
    "parties_name_only": "Parties shown by name only, with no number or handle",
    "pdf_tables_kind_from_columns": "Tables under no heading, classified by their columns",
    "pdf_tables_continued_from_previous_page": (
        "Tables continued from the previous page and joined to it"
    ),
    "pdf_text_lines_outside_tables_in_data_sections": (
        "Lines of text outside tables in message or call sections, not read"
    ),
    "extraction_time_unread": "Extraction times in the summary that could not be read",
    "pdf_subheadings_in_sections": "Sub-headings inside sections (kept in their section)",
    "attachment_files_hashed": "Attachment files found in the package and SHA-256 hashed",
    "attachment_files_encrypted_not_hashed": (
        "Attachment files encrypted in the package, so not hashed"
    ),
    "chats_without_messages": "Chats with no messages in the package",
    "cells_with_excel_escapes_decoded": (
        "Cells holding characters Excel stores escaped (such as _x000D_ for the carriage "
        "return of a line break), read as the characters they stand for"
    ),
}


# Shown first for every import made with an unverified reader (the UFDR and AXIOM importers,
# until their records have been checked against the tool that made the file). Attention level:
# the expert must see it, so the import needs review whatever its version. Since #117 the UFDR
# reader has been run on public packages stating report version 7.48 (the format notice,
# core/ingest/tested.py, says whether a package's version is in the tested set), but its counts
# have not been compared with Cellebrite Reader's own.
FORMAT_UNVERIFIED = (
    "Mabillon's UFDR reader is not yet verified: its record counts have not been compared with "
    "Cellebrite Reader's own. Before relying on a record, open the same record in Cellebrite "
    "Reader and compare (each record's locator gives its place in report.xml)."
)
FORMAT_UNVERIFIED_AXIOM = (
    "Mabillon's Magnet AXIOM reader is not yet verified. It was built from public descriptions of "
    "AXIOM's XML and Excel report exports and tested only on synthetic exports, never on a real "
    "one. Before relying on a record, open the same record in AXIOM Examine (or the examiner's "
    "portable case) and compare (each record's locator gives its artifact and hit, or its sheet "
    "and row)."
)
FORMAT_UNVERIFIED_LEAPP = (
    "Mabillon's iLEAPP and ALEAPP reader is not yet verified. It was built from LEAPP's published "
    "source and run on public test phones only, never on case data, and reads only the messages, "
    "calls and contacts tables. Before relying on a record, open the same record in the LEAPP "
    "report or LAVA and compare (each record's locator gives its table and row id)."
)
# Per importer: the unverified notice, the tool to compare records in, and what the file is.
READERS: dict[str, tuple[str, str, str]] = {
    "ufdr": (FORMAT_UNVERIFIED, "Cellebrite Reader", "package"),
    "axiom": (FORMAT_UNVERIFIED_AXIOM, "AXIOM Examine", "report"),
    "leapp": (FORMAT_UNVERIFIED_LEAPP, "the LEAPP report", "output"),
}


def reader_words(importer: str) -> tuple[str, str, str]:
    return READERS.get(importer, READERS["ufdr"])


def _spans_words(device: dict[str, Any], known: str) -> str:
    """What a phone's zone spans say, or why it has none (core.zones.no_spans_reason)."""
    if device.get("zone_spans"):
        return (
            "From its dated zone records, the phone is read as having kept one zone in these "
            "spans (assumed between records up to 31 days apart; a trip there and back between "
            f"two records would not show): {known}. Between and outside them the zone is not "
            "known: a change of zone, a logged change, a record that could not be used or more "
            "than 31 days with no zone record may fall there."
        )
    why = device.get("zone_spans_none_because") or {}
    if why.get("why") == "undated_name":
        names = " and ".join(why.get("names") or [])
        return (
            f"The phone also recorded {names} with no time, so it may have been the zone at any "
            "moment, inside the stretch of another zone: no span of time is known in which the "
            "phone kept one zone."
        )
    if why.get("why") == "unusable_undated":
        return (
            "A zone value or zone table that could not be used, or a logged zone change, has no "
            "time, so it may fall at any moment: no span of time is known in which the phone kept "
            "one zone."
        )
    if why.get("why") == "no_names":
        return (
            "The phone logged a zone change, but none of its zone tables names a zone, so no "
            "span of time is known for any zone."
        )
    if why.get("why") == "no_dated":
        return "None of its zone records has a time, so no span of time is known for any zone."
    return (
        "Its dated zone records show no span of time in which the phone is known to have kept "
        "one zone (they disagree at the instants they share, or could not be used)."
    )


def _leapp_device_items(device: dict[str, Any]) -> list[CoverageItem]:
    """What a LEAPP import read of the phone's time zone (core/ingest/leapp.device_facts)."""
    seen = device.get("zones_seen") or []
    fix = (
        " A claim with a time window is not tested until the phone's zone is set on the case "
        "screen (or with mabillon set-device-zone)."
    )
    if "zone_spans" in device:
        # the import found the phone did not keep one zone: one given zone would be read for
        # every record, including those after a change, so none is taken (core.zones)
        fix = (
            " A claim with a time window is not tested, and no zone can be given for this phone "
            "on the case screen: one zone would be read for every record, including any "
            "recorded after a change of zone, and put some of them hours off."
        )

    def span(z: dict[str, Any]) -> str:
        tables = ", ".join(z.get("tables") or [])
        when = f", {z['first']} to {z['last']}" if z.get("first") and z.get("last") else ""
        return f"{z['zone']} ({_n(int(z.get('rows') or 0), 'records')} in {tables}{when})"

    if device.get("timezone") and len(seen) == 1:
        return [
            CoverageItem(
                "info",
                "leapp_timezone",
                (
                    _t(
                        "The phone's time zone was read from the LEAPP output: "
                        + span(seen[0])
                        + ". It places every record from this phone, including any from times "
                        "the phone did not record its zone. Where it has no zone record within "
                        "a day of a claim's dates, a result another zone would change waits for "
                        "the examiner's answer about the zone."
                    ),
                ),
            )
        ]
    same = device.get("same_clock")
    if device.get("timezone") and same and len(seen) > 1:
        # several names, one clock: core/ingest/leapp._one_clock
        names = " and ".join(same["names"])
        return [
            CoverageItem(
                "info",
                "leapp_timezone_same_clock",
                (
                    _t(
                        f"The phone recorded its time zone as {names}, the same clock over this "
                        f"phone's records ({same['first']} to {same['last']}): every name has "
                        "the same UTC offset at every moment in that span, so the zone was set "
                        f"as {device['timezone']}, "
                        + (
                            "the name it recorded last. "
                            if same.get("chosen_by") == "recorded_last"
                            else "the first name in alphabetical order (no time says which it "
                            "recorded last). "
                        )
                        + "; ".join(span(z) for z in seen)
                        + "."
                    ),
                ),
            )
        ]
    items: list[CoverageItem] = []
    clashes = device.get("zone_offset_clashes") or {}
    unread = device.get("zones_not_read") or {}
    failed = device.get("zone_tables_not_read") or {}
    changes = device.get("zone_changes_logged")
    if len(seen) > 1:
        items.append(
            CoverageItem(
                "attention",
                "leapp_timezones_differ",
                (
                    _t(
                        f"The phone recorded {len(seen)} time zones, so none was set: "
                        + "; ".join(span(z) for z in seen)
                        + "."
                        + fix
                    ),
                ),
            )
        )
    elif device.get("zone_only_from_report") and seen:
        items.append(
            CoverageItem(
                "attention",
                "leapp_zone_only_from_report",
                (
                    _t(
                        "The phone's time zone was found only in a bug report, as it stood when "
                        "the report was taken: "
                        + "; ".join(span(z) for z in seen)
                        + ". A phone may change zone to where the report was taken, so no zone "
                        "was set." + fix
                    ),
                ),
            )
        )
    elif log := device.get("zone_change_log"):
        # core/ingest/leapp._zone_from_change_log: the log named zones but set none
        zones = list(log.get("zones") or [])
        missed = int(log.get("values_not_read") or 0)
        if len(zones) == 1:
            named = f"the zone {zones[0]}"
        elif zones:
            named = f"{len(zones)} zones ({', '.join(zones)})"
        else:
            named = "no zone name this reader knows"
        if missed:
            named += (
                f", and {_n(missed, 'values')} in it "
                + ("is" if missed == 1 else "are")
                + " missing or not a zone name this reader knows"
            )
        items.append(
            CoverageItem(
                "attention",
                "leapp_zone_change_log_not_used",
                (
                    _t(
                        "The phone's zone change log ("
                        + ", ".join(log.get("tables") or [])
                        + f") was read but set no zone: it names {named}. "
                        + (
                            f"It was not used because {log['not_used_because']}."
                            if log.get("not_used_because")
                            else "A log of zone changes gives the zone only when every value in "
                            "it is the same zone."
                        )
                        + fix
                    ),
                ),
            )
        )
    elif not clashes and not unread and not failed and not changes:
        items.append(
            CoverageItem(
                "attention",
                "leapp_no_timezone",
                (_t("No time zone for the phone was found in the LEAPP output." + fix),),
            )
        )
    # several names and one clock was handled above; any other phone that recorded several
    # zones carries spans (core.zones.zone_spans), [] when none could be known
    spans = device.get("zone_spans")
    if spans is not None:
        known = "; ".join(
            f"{s['zone']} at {s['from']}" if s["from"] == s["to"]
            else f"{s['zone']} from {s['from']} to {s['to']}"
            for s in spans
        )  # fmt: skip
        items.append(
            CoverageItem(
                "info",
                "leapp_zone_spans",
                (_t(_spans_words(device, known) + " Claims are not yet read by these spans."),),
            )
        )
    read = f" Beside them it recorded {'; '.join(span(z) for z in seen)}." if seen else ""
    if clashes:
        rows = "; ".join(f"{v} ({_n(int(n), 'records')})" for v, n in sorted(clashes.items()))
        items.append(
            CoverageItem(
                "attention",
                "leapp_timezone_offset_clash",
                (
                    _t(
                        "The phone recorded a time zone name beside a UTC offset that zone does "
                        f"not have at that time, so no zone was set: {rows}.{read}{fix}"
                    ),
                ),
            )
        )
    if unread:
        values = "; ".join(f"{v!r} ({_n(int(n), 'records')})" for v, n in sorted(unread.items()))
        items.append(
            CoverageItem(
                "attention",
                "leapp_timezone_not_read",
                (
                    _t(
                        "The phone recorded time zone values that are not zone names this "
                        f"reader knows, so no zone was set: {values}.{read}{fix}"
                    ),
                ),
            )
        )
    if changes:
        items.append(
            CoverageItem(
                "attention",
                "leapp_zone_changes_logged",
                (
                    _t(
                        "The phone's logs ("
                        + ", ".join(changes.get("tables") or [])
                        + ") record that its time zone changed "
                        f"{_n(int(changes['count']), 'times')}"
                        + (
                            f" ({changes['first']} to {changes['last']})"
                            if changes.get("first")
                            else ""
                        )
                        + (
                            f", {changes['undated']} of them with no time"
                            if changes.get("undated")
                            else ""
                        )
                        + f", so no one zone was set.{read}{fix}"
                    ),
                ),
            )
        )
    if failed:
        tables = "; ".join(f"{t} ({why})" for t, why in sorted(failed.items()))
        items.append(
            CoverageItem(
                "attention",
                "leapp_zone_table_not_read",
                (
                    _t(
                        "A table that records the phone's time zone, or its zone changes, could "
                        "not be read, and it may hold another zone or a change, so no zone was "
                        f"set: {tables}.{read}{fix}"
                    ),
                ),
            )
        )
    return items


# Record flags a UFDR import lists by locator: (level, words). {n} is the count with its noun;
# the other fields (_fill) agree with it.
_FLAG_WORDS: dict[str, tuple[Level, str]] = {
    "not_owner_mark_without_known_owner": (
        "attention",
        "{n} {be} marked as not sent by the phone's owner on an app where the package names no "
        "owner, so {they} {have} no direction; open each in {tool} before reading which way "
        "{they} went.",
    ),
    "app_notice_without_direction": (
        "attention",
        "{n} {be} {a}notice{s} the app put in the chat itself, with no person as the sender and "
        "no stated direction, so {they} {have} no direction; open each in {tool} before reading "
        "which way a call or message it tells of went.",
    ),
    "owner_marks_disagree": (
        "attention",
        "{n} {be} marked by the package as sent by the phone's owner and as not (the sender's "
        "own entry disagrees with its chat or the phone's own accounts), so {they} {have} no "
        "direction and no sender or receiver; open each in {tool} before reading who sent "
        "{them}.",
    ),
    "direction_columns_disagree": (
        "attention",
        "{n} {have} direction columns that disagree (one says sent, another received), so "
        "{they} {have} no direction and no sender or receiver; open each in {tool}.",
    ),
    "direction_disagrees_with_owner_marks": (
        "attention",
        "{n} {have} a stated direction that disagrees with the phone owner's marks (such as "
        "Status Sent on a message the owner did not send), so {they} {have} no direction and "
        "no sender or receiver; open each in {tool} before reading who sent {them}.",
    ),
    "sides_written_twice": (
        "attention",
        "{n} name{s0}, or may name, two different senders, or write{s0} one party's identifier, "
        "role or owner mark twice with two different values, so {they} {have} no direction and "
        "no sender or receiver; open each in {tool} before reading who sent {them}.",
    ),
    "body_written_twice": (
        "attention",
        "{n} {have} two different texts in one record. Both were kept, one under the other with a "
        "line holding ‖ between them; open each in {tool} before relying on what {they} say{s0}.",
    ),
    "duration_written_twice": (
        "attention",
        "{n} {have} two different lengths in one record, so no length was set; open each in "
        "{tool}.",
    ),
    "field_written_twice": (
        "attention",
        "{n} {have} another field written twice with two different values (such as the app, the "
        "status, the receiver, or a time whose second value has no offset or cannot be read). "
        "Two receivers of a message were both kept; of any other field, at most one was used. "
        "Open each in {tool} to see both.",
    ),
    "sender_also_receiver": (
        "attention",
        "{n} {be} written with the sender also among the receivers, so {they} {have} no "
        "direction and no sender or receiver; open each in {tool} before reading who sent {them}.",
    ),
    "call_sides_disagree": (
        "attention",
        "{n} {have} statements that disagree on who called whom (direction columns that "
        "disagree, two callers or what may be two on an outgoing call, one party's "
        "identifier, role or mark written twice, owner marks against the stated direction, the "
        "owner on both sides, or one party on both sides), so {they} {have} no "
        "direction and no caller or callee; open each in {tool}.",
    ),
    "call_side_names_several": (
        "attention",
        "{n} {have}, or may have, more than one caller or more than one callee, of whom only the "
        "first was stored on the call; open each in {tool} to see who was on {them}.",
    ),
    "side_named_unsurely": (
        "attention",
        "{n} {have} a sender, receiver, caller or callee that only another column names, by a name "
        "alone or as one of several people, so that side was left empty; open each in {tool} to "
        "see who was on {them}.",
    ),
    "text_names_several": (
        "attention",
        "{n} name{s0}, or may name, several people as the other side, of whom only the first was "
        "read there; open each in {tool} to see who sent {them} and who received {them}.",
    ),
    "call_party_unattributed": (
        "attention",
        "{n} {have} parties with no caller or callee role and no stated direction, so {they} "
        "{have} no caller or callee; open each in {tool}.",
    ),
    "direction_only_in_status": (
        "attention",
        "{n} {have} a direction only the Status column states, with no owner mark saying the "
        "same, so {they} {have} no direction; open each in {tool} before reading which way "
        "{they} went.",
    ),
    "app_given_only_as_service_id": (
        "attention",
        "{n} name{s0} no app but give{s0} a service id (such as net.whatsapp.WhatsApp), so "
        "{they} {be} under app unknown and no check reads {them} as that app; open each in "
        "{tool} to see the app.",
    ),
    "numbered_as_copy": (
        "attention",
        "{n} {be} numbered by the tool that made the report as a further copy of another row "
        "(such as '3(1)' after '3'), often the same database read at a second path. Each was "
        "imported as a record of its own, so a count of these messages may include one message "
        "twice; compare each with the row it copies before counting.",
    ),
    "may_be_held_twice": (
        "attention",
        "{n} {have} the same message id as another message, or {be} Google Messages' copy of a "
        "row in the phone's message store, but say{s0} something else (text, time, sender, "
        "recipients, attachments or record state). Both were imported, so a count over {them} "
        "stays open; compare each with the other in {tool} before counting.",
    ),
    "call_id_of_another_row": (
        "attention",
        "{n} {have} the call id of an earlier row with the same other party, so the two may be one "
        "call held twice. Both were imported, so a count over {them} stays open.",
    ),
    "same_id_says_something_else": (
        "attention",
        "{n} {have} the record id of an earlier message or call but say{s0} something else "
        "(words, people, time, direction, app, record state, attachments, or a call's length or "
        "answer). Both were imported, so a count over {them} stays open; compare each with the "
        "earlier one in {tool}.",
    ),
    "held_twice_kept_in_another_chat": (
        "attention",
        "{n} {be} not imported in this chat because the same message was imported from another "
        "chat; a search of this chat does not find {them}. Each is listed as held twice with "
        "the message imported in its place.",
    ),
    "thread_holds_only_messages_held_twice": (
        "attention",
        "{n} {be} {each}the first message of a chat whose every message repeats one imported from "
        "another chat, so that chat shows no messages in Mabillon. Each is listed as held twice "
        "with the message imported in its place; open the chat in {tool} to see it there.",
    ),
    "carved": (
        "attention",
        "{n} {be} marked as recovered by carving (rebuilt from raw or unallocated data), so "
        "{they} may be incomplete or wrong in text, time or parties. Each was imported; check "
        "each one in {tool} before relying on it.",
    ),
    "decoding_confidence_not_high": (
        "attention",
        "{n} {have} a decoding confidence other than high in the package; check {them} in "
        "{tool} before relying on {them}.",
    ),
    "attachment_file_not_in_package": (
        "attention",
        "{n} name{s0} an attachment file that is not in the package, so the file was not hashed.",
    ),
    "attachment_hash_differs": (
        "attention",
        "{n} {have} an attachment whose SHA-256 in the package differs from the hash stated for "
        "it in report.xml.",
    ),
    "attachment_without_name": (
        "attention",
        "{n} {have} an attachment with neither a file name nor a file, so it was not recorded.",
    ),
    "forwarded": (
        "attention",
        "{n} {be} marked as forwarded. Mabillon shows {them} as sent by whoever forwarded {them} "
        "and has not verified who first wrote {them}, so {they} cannot support or contradict a "
        "claim; check each one in {tool} before saying who wrote {them}.",
    ),
    "embedded_message_imported_separately": (
        "attention",
        "{n} {have} a forwarded or quoted message inside {them}; Mabillon imported each such "
        "message as a record of its own (at the locator plus /Embedded[n]), but who wrote which "
        "words is not verified, so {they} cannot support or contradict a claim; see {them} in "
        "{tool}.",
    ),
    "embedded_original_imported": (
        "attention",
        "{n} {be} {each}a forwarded or quoted message carried inside another message, imported "
        "separately and marked forwarded. The sender shown is the one the extraction "
        "names for the embedded message, not verified, so {they} cannot support or contradict a "
        "claim. The extraction's own message count does not include {them}.",
    ),
    "embedded_message_not_imported": (
        "attention",
        "{n} {have} a forwarded or quoted message nested inside {them} (a second level) whose "
        "text and attachments Mabillon did not import, so {they} cannot support or contradict a "
        "claim; see {them} in {tool}.",
    ),
    "attachment_file_ambiguous": (
        "attention",
        "{n} {have} an attachment whose file id taggedFiles lists more than once with different "
        "paths, so it was not linked to a file or hashed.",
    ),
    "related_copy_unmatched": (
        "attention",
        "{n} {be} {each}held only as a related copy (under another record's RelatedModels) that "
        "does not say what the record holding it says (app, text or duration, time, "
        "direction, parties, record state and attachments; a copied chat's messages one to "
        "one), so Mabillon did not "
        "import {them}; open each one in {tool}.",
    ),
    "duration_unread": ("attention", "{n} {have} a call duration Mabillon could not read."),
    "not_sent_or_received": (
        "attention",
        "{n} {be} stored as neither sent nor received (a draft, queued, outbox or failed "
        "message), so {they} {be} imported with direction unknown and none counts as sent.",
    ),
    "not_shown_as_sent": (
        "attention",
        "{n} {have} a status, folder, type or state that does not show {them} as sent (such as "
        "Draft, Unsent, Failed or Pending, or a word Mabillon does not know), so {they} {have} no "
        "direction and no sender, and none counts as sent; open each in {tool} before reading "
        "whether {they} {were} sent.",
    ),
    "status_not_read": (
        "attention",
        "{n} {be} shown as received and also {have} a status, folder or type Mabillon does not "
        "read (such as Failed or Pending), so {they} {were} imported as received; open each in "
        "{tool} to see what it says.",
    ),
    "message_sent_is_empty": (
        "attention",
        "{n} {be} from the phone's owner, but the Message Sent column does not say {they} {were} "
        "sent, so {they} {have} no direction and no sender, and none counts as sent; open each "
        "in {tool}.",
    ),
    "sent_not_stated": (
        "attention",
        "{n} {be} written as outgoing in a table that does not say whether a message was sent, "
        "failed or is a draft, so {they} {have} no direction and no sender, and none counts as "
        "sent.",
    ),
    "mms_may_have_more_receivers": (
        "attention",
        "{n} {be} {an}MMS written on the phone. LEAPP may leave out some of the people such a "
        "message went to, so no check reads one as sent to the people it names alone.",
    ),
    "system_row": (
        "attention",
        "{n} {be} {a}notice{s} the app wrote in the chat itself, so {they} {have} no direction "
        "and no sender; open each in {tool} before reading what {they} tell{s0} of.",
    ),
    "rows_of_one_group_call": (
        "attention",
        "{n} {be} {a}group call{s} the table writes on several rows, one for each other person. "
        "Each was imported once, with no direction, no caller and no callee, and everyone it "
        "names is listed beside it; open each in {tool} to see who called.",
    ),
    "message_id_of_another_row": (
        "attention",
        "{n} {have} an MSG ID that another row of the table has too, so each is named by its place "
        "in the table; find it in {tool} by its time and text.",
    ),
    "same_text_under_one_id": (
        "attention",
        "{n} repeat{s0} another row's MSG ID, time, number and text. Every row was kept, and a "
        "count that rests on such a row is left open, because one message may be held twice.",
    ),
    "subject_not_stored": (
        "attention",
        "{n} {have} a subject, which Mabillon does not store, so no search or quotation finds its "
        "words; open each in {tool} to read it.",
    ),
    "attachment_transcript_not_stored": (
        "attention",
        "{n} {have} an attachment with a transcript, which Mabillon does not store, so no search "
        "or quotation finds its words; open each in {tool} to read it.",
    ),
    "direction_not_stated": (
        "attention",
        "{n} {have} no direction in the {container}, so {they} {be} imported with direction "
        "unknown.",
    ),
    "call_type_not_incoming_outgoing_or_missed": (
        "attention",
        "{n} {have} a call type other than incoming, outgoing, missed or rejected (such as "
        "voicemail, blocked or answered elsewhere), so {they} {be} imported with direction "
        "unknown and neither side recorded; no check finds {them}, so the call log is not "
        "treated as read in full.",
    ),
    "service_not_read": (
        "attention",
        "{n} {have} a message service Mabillon does not read (not iMessage, SMS, MMS or RCS), so "
        "{they} {be} imported with no service and no check counts {them} toward a service a "
        "claim names.",
    ),
    "service_columns_disagree": (
        "attention",
        "{n} {have} two columns stating different message services, so {they} {be} imported "
        "with no service and no check counts {them} toward a service a claim names.",
    ),
    "call_kind_not_read": (
        "attention",
        "{n} {have} a value about whether {they} {be} a voice or a video call that Mabillon does "
        "not read, so no kind was recorded and no check counts {them} toward one a claim names.",
    ),
    "call_kind_columns_disagree": (
        "attention",
        "{n} {have} columns that disagree on whether {they} {be} a voice call, a video call or "
        "a voicemail, so no kind was recorded and no check counts {them} toward one a claim "
        "names.",
    ),
    "sent_without_own_account": (
        "attention",
        "{n} {be} sent from the phone but name{s0} no account or number for it, so no sender was "
        "recorded.",
    ),
    "received_without_sender": (
        "attention",
        "{n} {be} received but name{s0} no sender, so no sender was recorded.",
    ),
    "received_without_own_account": (
        "attention",
        "{n} {be} received but {do} not name the phone's own number or account, so the receivers "
        "are not all known; none were recorded, and a check holds {them} open as possibly to "
        "anyone.",
    ),
    # LEAPP sent MMS From (importer 0.4.2, Grok review on #307)
    "sent_mms_from_read_as_own": (
        "info",
        "{n} {be} {a}sent MMS whose From was read as the phone's own line, so that account is "
        "marked as one of the phone's own. This is inferred from the From of sent MMS; {tool} does "
        "not say which number is the phone's.",
    ),
    "sent_mms_from_not_a_number": (
        "info",
        "{n} {be} {a}sent MMS whose From is a display name, an email or a short code, so it was "
        "not read as the phone's own line.",
    ),
    "sent_mms_from_is_also_a_correspondent": (
        "info",
        "{n} {be} {a}sent MMS whose From is a number the phone's messages also name as a party, so "
        "it may be a correspondent's and was not read as the phone's own line.",
    ),
    "sent_mms_from_more_than_two_numbers": (
        "info",
        "{n} {be} {a}sent MMS among more than two different From numbers, so none was read as the "
        "phone's own line.",
    ),
    "sent_mms_from_messages_not_read": (
        "info",
        "{n} {be} {a}sent MMS whose From was not read as the phone's own line, because a message "
        "table needed to tell it from a correspondent's number could not be read.",
    ),
    "sender_name_only": (
        "info",
        "{n} name{s0} the sender by display name only. A display name is not taken as an "
        "account (two people can share one), so no sender was recorded and a claim about who "
        "sent {them} is not tested from {them}.",
    ),
    "recovered_record_may_repeat_another": (
        "attention",
        "{n} {be} recovered from the app database's free space or journal, not read from its "
        "live records, so each may repeat a live message; a count over {them} is inconclusive.",
    ),
    "call_notice_read_as_call": (
        "info",
        '{n} {be} {a}call notice{s} in the app\'s chat ("[Phone call ...]"), imported as the '
        "app's call{s}, not as {a}message{s}.",
    ),
    "call_placed_by_another_app": (
        "attention",
        "{n} {be} written to the phone's call log by an app other than the phone's own "
        "telephony, so {they} may be that app's call{s}; {they} {be} kept in the call log with "
        "neither side recorded, so no check reads {them} as {a}phone call{s}, and neither the call "
        "log nor any chat app's calls are treated as read in full.",
    ),
    "call_package_not_stated": (
        "attention",
        "{n} {be} in the phone's call log with no app package named, so {they} may be another "
        "app's call{s}; {they} {be} kept as {a}phone call{s}, and neither the call log nor any "
        "chat app's calls are treated as read in full.",
    ),
    "call_notice_shape_not_checked": (
        "attention",
        "{n} open{s0} like a call notice in the app's chat but {be} not in the form checked "
        "against a UFDR, so {they} {be} kept as {a}message{s}, and the app's calls are not treated "
        "as read in full.",
    ),
    "group_call_parties_not_read": (
        "attention",
        "{n} {be} {a}group call{s}; the parties are not read, so {they} {be} imported with "
        "direction unknown and neither side recorded, and the app's calls are not treated as "
        "read in full.",
    ),
    "call_not_incoming_outgoing_or_missed": (
        "attention",
        "{n} {have} a direction or result other than the incoming, outgoing or missed calls "
        "checked against a UFDR, so {they} {be} imported with direction unknown and neither "
        "side recorded; the app's calls are not treated as read in full.",
    ),
    "may_be_read_twice": (
        "attention",
        "{n} {be} from a table LEAPP read from one database under two paths that name the same "
        "file, but its rows are not each held that many times, so no copy was set aside and "
        "any of them may be one; a count of messages over {them} is inconclusive, and a call "
        "count is held open when two calls fall within a minute, as a copy and its row do.",
    ),
    "may_be_several_messages": (
        "attention",
        "{n} {be} grouped from parts with more than one text in the same second; LEAPP gives no "
        "message id, so each may be several messages joined, and a count over {them} is "
        "inconclusive.",
    ),
    "may_be_same_as_an_sms_or_mms_message": (
        "attention",
        "{n} {have} the same direction and text as an SMS or MMS within two seconds, but the "
        "other party of one of them is not named or is a group, so it cannot be compared; {they} "
        "{be} imported, and a count over {them} may count one message twice.",
    ),
    "media_file_not_in_extraction": (
        "attention",
        "{n} name{s0} a media file that the parser did not find in the extraction, so only its "
        "name was recorded as the attachment.",
    ),
    "no_body_or_attachment": ("info", "{n} {have} no text and no attachment stored."),
    "no_time": ("attention", "{n} {have} no time in the {container}, so no time was set."),
    "duration_not_readable": (
        "attention",
        "{n} {have} a call length in the {container} that Mabillon could not read as whole "
        "seconds, so {they} {be} imported with length unknown.",
    ),
}


@dataclass(frozen=True)
class CoverageItem:
    level: Level
    code: str
    parts: tuple[Segment, ...]
    locators: tuple[str, ...] = ()  # where to look, capped (see MAX_LISTED in the importer)

    @property
    def plain(self) -> str:
        return "".join(t for t, _q in self.parts)


@dataclass(frozen=True)
class CoverageSummary:
    source_id: str
    file_name: str
    importer: str
    importer_version: str
    status: Literal["complete", "needs_review"]
    headline: str
    items: tuple[CoverageItem, ...] = field(default=())

    @property
    def format_unverified(self) -> bool:
        """The import was made with a reader not yet checked against a real file."""
        return any(i.code == "format_unverified" for i in self.items)

    @property
    def attention(self) -> list[CoverageItem]:
        return [i for i in self.items if i.level == "attention"]

    @property
    def unusable_time(self) -> CoverageItem | None:
        """The records whose date Mabillon does not use, when the file has some."""
        return next((i for i in self.items if i.code == UNUSABLE_TIME), None)

    @property
    def info(self) -> list[CoverageItem]:
        return [i for i in self.items if i.level == "info"]


# ---------------------------------------------------------------- loading


def load(conn: sqlite3.Connection, source_id: str) -> SourceCoverage | None:
    """The coverage record for one source. Imports from before importer 0.2.0 wrote it to the
    audit log only, so that is read when the table has no row."""
    row = conn.execute(
        "SELECT source_id, importer, importer_version, payload_json FROM source_coverage"
        " WHERE source_id = ?",
        (source_id,),
    ).fetchone()
    if row is not None:
        return SourceCoverage(
            source_id=row[0], importer=row[1], importer_version=row[2], payload=json.loads(row[3])
        )
    for (payload_json,) in conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = 'import' ORDER BY seq DESC"
    ):
        p = json.loads(payload_json)
        if p.get("source_id") == source_id:
            return SourceCoverage(
                source_id=source_id,
                importer=str(p.get("importer", "")),
                importer_version=str(p.get("importer_version", "")),
                payload=p,
            )
    return None


def load_all(conn: sqlite3.Connection) -> list[SourceCoverage]:
    ids = [r[0] for r in conn.execute("SELECT id FROM sources WHERE kind != 'govdoc' ORDER BY id")]
    return [c for c in (load(conn, i) for i in ids) if c is not None]


def summary(conn: sqlite3.Connection, source_id: str) -> CoverageSummary | None:
    """The summary for one source, or None when it has no coverage record (a govdoc)."""
    c = load(conn, source_id)
    if c is None:
        return None
    return _dated(conn, summarize(c, _zone_words(conn, source_id)))


def summaries(conn: sqlite3.Connection) -> list[CoverageSummary]:
    """One summary per imported evidence source, in source id order."""
    return [_dated(conn, summarize(c, _zone_words(conn, c.source_id))) for c in load_all(conn)]


def _zone_words(conn: sqlite3.Connection, source_id: str) -> list[str]:
    """A phone's time zone as its file states it, when Mabillon does not read the words
    ("(UTC-05:00) Indiana (East)"; find I32) and the examiner has given none. Read from the
    stored zone, so an older import says it too."""
    from core.zones import given_zones, stated_zone

    rows = conn.execute(
        "SELECT id, timezone FROM devices WHERE source_id = ? ORDER BY id", (source_id,)
    )
    unread = [(did, tz) for did, tz in rows if tz and stated_zone(tz) is None]
    given = given_zones(conn) if unread else {}
    return [tz for did, tz in unread if did not in given]


UNUSABLE_TIME = "unusable_time"


def _dated(conn: sqlite3.Connection, s: CoverageSummary) -> CoverageSummary:
    """The summary with how many records have a date Mabillon does not use (core/usable_time.py).
    Counted from the case, so an earlier import has it too. The records were read, so it is no
    item to review and the headline does not count it."""
    found = {k: v for k, v in unusable_records(conn, s.source_id).items() if v}
    if not found:
        return s
    n = sum(map(len, found.values()))
    have, their = ("has", "its") if n == 1 else ("have", "their")
    said = (
        f"{' and '.join(_n(len(v), k) for k, v in found.items())} {have} a date before 1990 or "
        f"more than two days after the import. Mabillon does not use it as {their} time, so a "
        "claim about a time can stay open."
    )
    places = tuple(x for v in found.values() for x in v)
    return replace(s, items=(CoverageItem("info", UNUSABLE_TIME, (_t(said),), places), *s.items))


# ---------------------------------------------------------------- summarising


def _n(count: int, word: str) -> str:
    return f"{count:,} {word}" if count != 1 else f"1 {word.removesuffix('s')}"


def _q(text: object) -> Segment:
    return (str(text), True)


def _t(text: str) -> Segment:
    return (text, False)


def _names(values: list[str]) -> list[Segment]:
    out: list[Segment] = []
    for i, v in enumerate(values):
        if i:
            out.append(_t(", "))
        out.append(_q(v))
    return out


def _table_items(t: dict, xml: bool = False, importer: str = "ufdr") -> list[CoverageItem]:
    """Items for one table (a sheet or PDF table), or one record type of a UFDR (`xml`)."""
    items: list[CoverageItem] = []
    name = str(t.get("name"))
    kind = str(t.get("kind") or "")
    records = _RECORD_WORDS.get(kind, "records")
    where = [_t("In "), _q(name), _t(", ")]
    for f in t.get("missing_key_fields", []) or []:
        items.append(
            CoverageItem(
                "attention",
                f"missing_{f}",
                (*where, _t(f"there is no {_KEY_FIELD_WORDS.get(f, f + ' column')}.")),
            )
        )
    for reason, count in sorted((t.get("rows_skipped") or {}).items()):
        if reason in ("empty", "repeated_header"):
            continue
        items.append(
            CoverageItem(
                "attention",
                f"rows_skipped_{reason}",
                (
                    *where,
                    _t(
                        f"{_n(count, 'records' if xml else 'rows')} "
                        + _fill("{were} not imported: {they} ", count)
                        + _fill(_SKIP_REASON_WORDS.get(reason, reason.replace("_", " ")), count)
                        + "."
                    ),
                ),
                tuple((t.get("skipped_locators") or {}).get(reason, [])),
            )
        )
    for problem, count in sorted((t.get("time_problems") or {}).items()):
        items.append(
            CoverageItem(
                "attention",
                f"times_{problem}",
                (
                    *where,
                    _t(
                        f"{_n(count, 'time values')} "
                        + _fill(_TIME_PROBLEM_WORDS.get(problem, problem.replace("_", " ")), count)
                        + "."
                    ),
                ),
                tuple((t.get("time_problem_locators") or {}).get(problem, [])),
            )
        )
    for d in t.get("duplicate_columns") or []:
        if not isinstance(d, dict):
            continue
        key = d.get("field") in _KEY_DUPLICATE_FIELDS and d.get("read_for") != "compare"
        items.append(
            CoverageItem(
                "attention" if key else "info",
                "duplicate_column",
                (
                    *where,
                    _t("column "),
                    _q(d.get("column")),
                    _t(
                        " was read only for the message's service or the kind of call: an earlier "
                        "column, "
                        if d.get("read_for") == "kind"
                        else " was compared, record by record, with another column, "
                        if d.get("read_for") == "compare"
                        else " was not read: another column, "
                    ),
                    _q(d.get("used")),
                    _t(
                        ", which holds the same field; a record where the two differ is listed "
                        "apart."
                        if d.get("read_for") == "compare"
                        else ", holds the same field."
                    ),
                ),
            )  # fmt: skip
        )
    not_filled = t.get("merged_columns_not_filled") or []
    if not_filled:
        items.append(
            CoverageItem(
                "attention",
                "merged_cells_not_filled",
                (
                    *where,
                    _t(
                        "merged cells span several rows in columns whose value Mabillon does not "
                        "copy to every row (text, times, attachments, flags); only the first "
                        "row of each merge has the value. Columns: "
                    ),
                    *_names(not_filled),
                    _t("."),
                ),
            )
        )
    _notice, tool, container = reader_words(importer)
    for loc_reason, locs in sorted((t.get("flagged_locators") or {}).items()):
        if loc_reason in _FLAG_WORDS:
            level, words = _FLAG_WORDS[loc_reason]
            n = int((t.get("flag_counts") or {}).get(loc_reason, len(locs)))
            items.append(
                CoverageItem(
                    level,
                    loc_reason,
                    (
                        *where,
                        _t(_fill(words, n, n=_n(n, "records"), tool=tool, container=container)),
                    ),
                    tuple(locs),
                )
            )
        elif loc_reason == "body_at_excel_cell_limit":
            items.append(
                CoverageItem(
                    "attention",
                    "body_at_excel_cell_limit",
                    (
                        *where,
                        _t(
                            f"{_n(len(locs), 'message texts')} may be cut off at "
                            "Excel's 32,767-character cell limit."
                        ),
                    ),  # fmt: skip
                    tuple(locs),
                )
            )
    unknown = t.get("unknown_columns") or []
    if unknown:
        items.append(
            CoverageItem(
                "info",
                "unknown_columns",
                (
                    *where,
                    _t(f"{'fields' if xml else 'columns'} Mabillon does not read: "),
                    *_names(unknown),
                    _t("."),
                ),
            )
        )
    for col, off in sorted((t.get("header_offsets") or {}).items()):
        items.append(
            CoverageItem(
                "info",
                "header_offset",
                (
                    *where,
                    _t("times in "),
                    _q(col),
                    _t(f" were read at UTC{_fmt_off(off)}, from the column name."),
                ),  # fmt: skip
            )
        )
    for col, zone in sorted((t.get("header_zone_names") or {}).items()):
        items.append(
            CoverageItem(
                "info",
                "header_zone_name",
                (
                    *where,
                    _t("column "),
                    _q(col),
                    _t(" names the zone "),
                    _q(zone),
                    _t(", which is not a UTC offset, so it was not applied."),
                ),
            )  # fmt: skip
        )
    filled = int(t.get("merged_cells_filled") or 0)
    if filled:
        items.append(
            CoverageItem(
                "info",
                "merged_cells_filled",
                (
                    *where,
                    _t(
                        f"{_n(filled, 'cells')} of merged chat, party or app columns "
                        "took the merged value."
                    ),
                ),  # fmt: skip
            )
        )
    for note in t.get("header_notes") or []:
        items.append(CoverageItem("info", "header_note", (*where, _q(note))))
    if t.get("app_from_title"):
        items.append(
            CoverageItem(
                "info",
                "app_from_title",
                (
                    *where,
                    _t("the app was taken from the title: "),
                    _q(t["app_from_title"]),
                    _t("."),
                ),
            )  # fmt: skip
        )
    no_body = (t.get("flagged_locators") or {}).get("no_body_or_attachment")
    if no_body:
        items.append(
            CoverageItem(
                "info",
                "no_body_or_attachment",
                (
                    *where,
                    _t(
                        f"some {records} have no text and no attachment stored. Each was kept, but "
                        "no check counts one as a message or takes one as contact."
                    ),
                ),
                tuple(no_body),
            )
        )
    return items


def _ufdr_items(u: dict) -> list[CoverageItem]:
    """What a UFDR package held beyond its records: extractions, files, record states."""
    items: list[CoverageItem] = []
    partial = u.get("partial_extractions") or []
    if partial:
        items.append(
            CoverageItem(
                "attention",
                "partial_extraction",
                (
                    _t("The package marks these extractions as holding partial data: "),
                    *_names([str(x) for x in partial]),
                    _t(". Records missing from them may be on the phone."),
                ),
            )
        )
    exts = u.get("extractions") or []
    if len(exts) > 1:
        items.append(
            CoverageItem(
                "info",
                "several_extractions",
                (
                    _t(f"The package holds {len(exts)} extractions of one device, read together: "),
                    *_names([str(e.get("name") or e.get("type") or "?") for e in exts]),
                    _t(". A record that appears in more than one may be imported more than once."),
                ),
            )  # fmt: skip
        )
    if u.get("namespace") and not u.get("namespace_known"):
        items.append(
            CoverageItem(
                "info",
                "unknown_namespace",
                (
                    _t("report.xml uses the XML namespace "),
                    _q(u["namespace"]),
                    _t(", which Mabillon has not seen documented; it was read the same way."),
                ),
            )
        )
    files = int(u.get("package_files") or 0)
    hashed = int(u.get("package_files_hashed") or 0)
    if files:
        items.append(
            CoverageItem(
                "info",
                "package_files",
                (
                    _t(
                        f"The package holds {_n(files, 'other files')} (pictures, databases and "
                        f"other extracted files). Mabillon read report.xml and hashed "
                        f"{_n(hashed, 'files')} attached to messages; it did not read the rest."
                    ),
                ),
            )
        )
    tagged = int(u.get("tagged_files") or 0)
    if tagged:
        items.append(
            CoverageItem(
                "info",
                "tagged_files",
                (
                    _t(
                        f"report.xml lists {_n(tagged, 'files')}; "
                        "Mabillon does not import that list."
                    ),
                ),
            )
        )
    states = u.get("deleted_state_values") or {}
    if states:
        parts: list[Segment] = [_t("Record states as the package gives them: ")]
        for i, (k, v) in enumerate(sorted(states.items())):
            parts += [*([_t(", ")] if i else []), _q(k), _t(f" ({v:,})")]
        parts.append(_t(". Mabillon stores only what the package states."))
        items.append(CoverageItem("info", "record_states", tuple(parts)))
    return items


def _fmt_off(off: int) -> str:
    sign = "-" if off < 0 else "+"
    h, m = divmod(abs(off), 60)
    return f"{sign}{h}" + (f":{m:02d}" if m else "")


def summarize(c: SourceCoverage, zone_words: Sequence[str] = ()) -> CoverageSummary:
    """`zone_words`: the zone the file states for its phone, in words Mabillon does not read; no
    zone is set until an examiner gives one."""
    p = c.payload
    items: list[CoverageItem] = []
    xml = p.get("layout") == "xml"  # a UFDR: record types, not sheets or tables
    if p.get("format_support") == "unverified":
        notice = reader_words(str(p.get("importer", "")))[0]
        items.append(CoverageItem("attention", "format_unverified", (_t(notice),)))
    tables = [t for t in p.get("tables", []) if isinstance(t, dict)]
    not_imported = [e for e in p.get("not_imported", []) or [] if isinstance(e, dict)]
    items += [
        CoverageItem(
            "attention",
            "zone_not_read",
            (
                _t("The file states the phone's time zone as \""),
                _q(tz),
                _t(
                    '", which Mabillon does not read. A claim with a time window is not tested '
                    "until the phone's zone is set on the case screen (or with mabillon "
                    "set-device-zone)."
                ),
            ),
        )
        for tz in zone_words
    ]
    if several := p.get("device_zones_stated"):
        items.append(
            CoverageItem(
                "attention",
                "zones_stated_differ",
                (
                    _t("The file states more than one time zone for the phone: "),
                    *_names([str(z) for z in several]),
                    _t(
                        ". No one zone was set, so a claim with a time window is not tested, and "
                        "no zone can be given for this phone on the case screen."
                    ),
                ),
            )
        )
    if p.get("importer") == "leapp":
        items += _leapp_device_items((p.get("leapp") or {}).get("device") or {})
    if p.get("importer") == "leapp":
        # A table Mabillon reads that could not be read through: its app is not read in full.
        failed = [e for e in not_imported if e.get("read_failed")]
        not_imported = [e for e in not_imported if not e.get("read_failed")]
        for e in failed:
            if not e.get("may_hold_records", True):
                # counted empty: its records are not missing, but the read still failed
                items.append(
                    CoverageItem(
                        "info",
                        "leapp_artifact_empty_not_read",
                        (
                            _q(e.get("name")),
                            _t(
                                f" could not be read: {e.get('reason')}. No records are "
                                "known to be missing from it: its table is empty, or the "
                                "LEAPP output counts none and has no table for it."
                            ),
                        ),
                    )
                )
                continue
            items.append(
                CoverageItem(
                    "attention",
                    "leapp_artifact_not_read",
                    (
                        _q(e.get("name")),
                        _t(
                            f" could not be read: {e.get('reason')}. None of its records were "
                            "imported, so a claim resting on its app is not tested from this "
                            "source, and an absence there is not shown."
                        ),
                    ),
                )
            )
        stopped = [str(e.get("name")) for e in not_imported if e.get("module_stopped")]
        not_imported = [e for e in not_imported if not e.get("module_stopped")]
        if stopped:
            items.append(
                CoverageItem(
                    "attention",
                    "leapp_modules_stopped",
                    (
                        _t(f"LEAPP says {_n(len(stopped), 'modules')} did not finish: "),
                        *_names(stopped),
                        _t(
                            ". Anything read there is missing here, and is not shown to be "
                            "absent from the phone."
                        ),
                    ),
                )
            )
    if p.get("importer") == "leapp" and not_imported:
        # LEAPP parses hundreds of artifacts; one line names every one Mabillon did not read.
        # One with no stated count may hold records too (Claude review on #264).
        with_rows = [
            e for e in not_imported if e.get("may_hold_records", (e.get("records") or 0) > 0)
        ]
        names = sorted({str(e.get("name")) for e in with_rows})
        parts: list[Segment] = [
            _t(
                _fill(
                    "{n} in the LEAPP output {were} not imported: Mabillon reads only its "
                    "messages, calls and contacts tables, so a claim resting on any other app or "
                    "artifact is not tested from this source, and a record missing from {them} is "
                    "not shown to be absent from the phone.",
                    len(not_imported),
                    n=_n(len(not_imported), "other artifacts"),
                )
            )
        ]
        if names:
            parts += [_t(f" Those holding records ({len(names)}): "), *_names(names), _t(".")]
        items.append(CoverageItem("attention", "not_imported", tuple(parts)))
        not_imported = []
    for entry in not_imported:
        reason = str(entry.get("reason", ""))
        deliberate = reason == "category not imported" or reason.startswith("section '")
        rows, lines = entry.get("rows"), entry.get("lines")
        records = entry.get("records")
        parts: list[Segment] = [_q(entry.get("name")), _t(" was not imported")]
        if isinstance(records, int):
            parts.append(_t(f" ({_n(records, 'records')})"))
        elif isinstance(rows, int):
            parts.append(_t(f" ({_n(rows, 'rows')}, any header included)"))
        elif isinstance(lines, int):
            parts.append(_t(f" ({_n(lines, 'lines')} of text)"))
        parts.append(_t(": " + _reason_words(reason)))
        if entry.get("section"):
            parts += [_t(" (section "), _q(entry["section"]), _t(")")]
        parts.append(_t("."))
        cols = entry.get("columns") or []
        if cols:
            parts += [_t(" Its first row: "), *_names(cols), _t(".")]
        items.append(
            CoverageItem(
                "info" if deliberate else "attention",
                "category_not_imported" if deliberate else "not_imported",
                tuple(parts),
            )
        )
    for t in tables:
        items += _table_items(t, xml, str(p.get("importer", "")))
    borrowed: dict[tuple[str, str], list[str]] = {}
    for t in tables:
        basis, order = t.get("date_order_basis"), t.get("date_order")
        if basis in ("other tables in the report", "stated at import", "field name") and order in (
            "dmy",
            "mdy",
        ):
            borrowed.setdefault((basis, order), []).append(str(t.get("name")))
    for (basis, order), names in borrowed.items():
        words = "day first" if order == "dmy" else "month first"
        why = {
            "other tables in the report": (
                "because other tables in the same report decide the order"
            ),
            "field name": "as the date format in the time field's name states",
        }.get(basis, "as stated at import")
        items.append(
            CoverageItem(
                "info",
                "date_order",
                (_t("Dates in "), *_names(names), _t(f" were read {words}, {why}.")),
            )
        )
    counts = p.get("counts", {}) or {}
    for key, words in _ATTENTION_COUNTERS.items():
        if counts.get(key):
            items.append(CoverageItem("attention", key, (_t(f"{words}: {counts[key]:,}."),)))
    for key, words in _INFO_COUNTERS.items():
        if counts.get(key):
            items.append(CoverageItem("info", key, (_t(f"{words}: {counts[key]:,}."),)))
    unmapped = p.get("unmapped_direction_values") or {}
    if unmapped:
        items.append(
            CoverageItem(
                "info",
                "unmapped_direction_values",
                (
                    _t(
                        "Direction values Mabillon does not read, or that disagree with another "
                        "column of the same record: "
                    ),
                    *_names(sorted(unmapped)),
                    _t("."),
                ),
            )
        )
    missing = p.get("categories_not_found")
    if missing:
        names = [KIND_WORDS.get(k, k) for k in missing]
        items.append(
            CoverageItem(
                "info",
                "categories_not_found",
                (
                    _t(
                        f"The {'package' if xml else 'report'} has no "
                        f"{'records' if xml else 'section'} Mabillon reads for "
                        + ", ".join(names)
                        + f". That means only that the {'package' if xml else 'report'} does "
                        "not include them, not that the phone had none."
                    ),
                ),
            )
        )
    if p.get("summary_found") is False:
        items.append(
            CoverageItem(
                "info",
                "no_summary",
                (
                    _t(
                        "The package has no device metadata Mabillon recognises, so the "
                        "extraction time and device were not read from it."
                        if xml
                        else "The report has no summary Mabillon recognises, so the extraction "
                        "time, device and report time zone were not read from it."
                    ),
                ),
            )
        )
    stated = p.get("date_order_stated_at_import")
    if stated:
        words = "day first" if stated == "dmy" else "month first"
        items.append(
            CoverageItem(
                "info", "date_order_stated", (_t(f"Date order stated at import: {words}."),)
            )
        )
    tz_raw = p.get("report_time_zone_raw")
    if tz_raw is not None and p.get("report_offset_min_applied") is None:
        items.append(
            CoverageItem(
                "info",
                "report_time_zone_not_fixed",
                (
                    _t("The report's time zone setting "),
                    _q(tz_raw),
                    _t(" is not a fixed UTC offset, so it was not applied to times without one."),
                ),
            )  # fmt: skip
        )
    hidden = p.get("hidden_sheets") or []
    if hidden:
        items.append(
            CoverageItem(
                "info",
                "hidden_sheets",
                (_t("Hidden sheets, read like the others: "), *_names(hidden), _t(".")),
            )
        )
    multi = p.get("accounts_with_multiple_display_names") or []
    if multi:
        items.append(
            CoverageItem(
                "info",
                "accounts_with_multiple_display_names",
                (
                    _t("Accounts shown with more than one display name (the first is stored): "),
                    *_names(multi),
                    _t("."),
                ),
            )  # fmt: skip
        )
    if isinstance(p.get("ufdr"), dict):
        items += _ufdr_items(p["ufdr"])
    for note in p.get("notes", []) or []:
        # Notes with report text in them are rendered above from structured fields; only
        # Mabillon's own fixed notes are shown as they are.
        if note.startswith(_OWN_NOTES):
            items.append(CoverageItem("info", "note", (_t(note),)))

    imported = sum(int(t.get("rows_imported") or 0) for t in tables)
    read = sum(int(t.get("rows_read") or 0) for t in tables)
    n_not = len(p.get("not_imported", []) or [])
    attention = [i for i in items if i.level == "attention"]
    rw, tw = ("records", "record types") if xml else ("rows", "tables")
    head = (
        f"Imported all {_n(read, rw)} read" if imported == read and read != 1
        else f"Imported {_n(imported, rw)} of {_n(read, rw)} read"
    )  # fmt: skip
    headline = (
        ("Unverified format. " if p.get("format_support") == "unverified" else "")
        + f"{head} from {_n(len(tables), tw)}"
        + (f"; {_n(n_not, 'parts')} of the report not imported" if n_not else "")
        + (
            f". {_n(len(attention), 'items')} to review."
            if attention
            else ". Nothing needs review."
        )
    )
    return CoverageSummary(
        source_id=c.source_id,
        file_name=str(p.get("file_name", "")),
        importer=c.importer,
        importer_version=c.importer_version,
        status="needs_review" if attention else "complete",
        headline=headline,
        items=tuple(items),
    )


_OWN_NOTES = ("Text comes from PDF layout", "Pages with no ruled table")


def _reason_words(reason: str) -> str:
    if reason == "category not imported" or reason.startswith("section '"):
        return "Mabillon does not import this category"
    if reason == "model type not recognised":
        return "Mabillon does not know this record type, so its records were not read"
    return reason


def where(item: CoverageItem, limit: int = 5) -> str:
    """'see Chats!3, Chats!7, ...': the first rows or tables to open, or '' when none."""
    if not item.locators:
        return ""
    more = ", ..." if len(item.locators) > limit else ""
    return f"see {', '.join(item.locators[:limit])}{more}"


def render(item: CoverageItem, quote: Callable[[str], str], escape: Callable[[str], str]) -> str:
    """One item as markup: text from the report through `quote` (the screen's and the
    report's q()), Mabillon's own words through `escape`, then where to look."""
    body = "".join(quote(t) if quoted else escape(t) for t, quoted in item.parts)
    loc = where(item)
    return body + (f" ({escape(loc)})" if loc else "")


def format_text(s: CoverageSummary, limit: int = 8) -> str:
    """Plain-text summary for the command line: the headline, then every item to review,
    then up to `limit` informational items."""
    lines = [f"Import coverage for {s.file_name} ({s.source_id}): {s.headline}"]
    for i in s.attention:
        loc = where(i)
        lines.append(f"  ! {i.plain}" + (f" [{loc}]" if loc else ""))
    for i in s.info[:limit]:
        lines.append(f"  - {i.plain}")
    if len(s.info) > limit:
        lines.append(f"  - and {len(s.info) - limit} more notes in the case's coverage record")
    return "\n".join(lines)
