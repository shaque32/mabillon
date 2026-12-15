"""Independent dump of a Cellebrite report.xml (ElementTree only, never Mabillon's importer).

The validation keys cite records by this dump's source_index (eval/validation/PREREGISTERED.md);
it made the iOS 15 dump in project files, and the scorer's test runs it on synthetic packages.
It imports nothing from core/ on purpose.

Usage: python3 -I -m eval.validation.dump_ufdr <report.xml> <out_dir>
Writes messages.jsonl (chat messages, and standalone instant messages, SMS and MMS; a standalone
SMS or MMS row says which in "model"), calls.jsonl, contacts.jsonl, chats.jsonl and
accounts.jsonl (the phone's own UserAccount records).
Every row keeps the model id and source_index so a key can cite the record.
Only top-level records are written; a model nested in another is read as part of its holder.

Each row also carries, for the import check (eval/validation/import_check.py):
- "order": [n, j], its place in the file: the n-th top-level model, and j the message's place
  in its chat (0 for a top-level record);
- "locator": its place in report.xml, 1-based in document order per model type across the
  file's top-level models (`Call[4]`, `SMS[12]`), and a chat's message by its place in the
  chat's Messages field (`Chat[3]/Messages[17]`);
- "fields": every simple field of the model, by name as written, with its first value's text
  exactly as written ("" for an empty value, None for a field with no value);
- "models": every model field, by name as written (Parties, From, To, Entries, Attachments...),
  each model with its type and its own "fields".
These are read here from the XML alone, never from Mabillon's importer.
"""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

NS = "{http://pa.cellebrite.com/report/2.0}"


def t(el):
    return el.tag.removeprefix(NS)


def field(m, name):
    for c in m:
        if t(c) == "field" and c.get("name") == name:
            v = c.find(NS + "value")
            if v is None:
                return None
            return (v.get("formattedTimestamp") and v.text) or v.text
    return None


def party(p):
    return {
        "id": field(p, "Identifier"),
        "name": field(p, "Name"),
        "owner": field(p, "IsPhoneOwner") == "True",
    }


def parties(m, name):
    out = []
    for c in m:
        if t(c) in ("multiModelField", "modelField") and c.get("name") == name:
            out += [party(p) for p in c.findall(NS + "model")]
    return out


def fields(m):
    """Every simple field, by name as written: the first value's text as written."""
    out = {}
    for c in m:
        if t(c) != "field":
            continue
        name = c.get("name")
        if name is None or name in out:
            continue  # the first of a repeated field, as the first value of a field
        v = c.find(NS + "value")
        out[name] = None if v is None else (v.text or "")
    return out


def models(m, skip=()):
    """Every model field but `skip`, by name as written: each model's type and fields."""
    out = {}
    for c in m:
        if t(c) not in ("multiModelField", "modelField") or c.get("name") in skip:
            continue
        out.setdefault(c.get("name"), []).extend(
            {"type": x.get("type"), "fields": fields(x)} for x in c.findall(NS + "model")
        )
    return out


def plain(m, locator, order, skip=()):
    """The keys every row carries for the import check."""
    return {"locator": locator, "order": order, "fields": fields(m), "models": models(m, skip)}


def message(m, chat=None, related=False):
    atts = []
    for c in m:
        if t(c) == "multiModelField" and c.get("name") == "Attachments":
            atts = [field(a, "Filename") for a in c.findall(NS + "model")]
    frm = parties(m, "From")
    return {
        "kind": "message",
        "id": m.get("id"),
        "source_index": m.get("source_index"),
        "deleted_state": m.get("deleted_state"),
        "related": related,
        "app": field(m, "Source"),
        "chat_id": chat.get("id") if chat is not None else None,
        "time_utc": field(m, "TimeStamp"),
        "from": frm[0] if frm else None,
        "to": parties(m, "To"),
        "body": field(m, "Body"),
        "attachments": atts,
        "type": field(m, "Type"),
    }


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    src, out = Path(argv[0]), Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    files = {
        k: open(out / f"{k}.jsonl", "w", encoding="utf-8")
        for k in ("messages", "calls", "contacts", "chats", "accounts")
    }
    depth = 0
    seen = {}  # top-level models read so far per type, for the locator
    top = 0  # top-level models read so far
    # Public test packages only; Python's expat resolves no external entities.
    for ev, el in ET.iterparse(src, events=("start", "end")):  # noqa: S314
        if ev == "start":
            if t(el) == "model":
                depth += 1
            continue
        if t(el) != "model":
            continue
        depth -= 1
        if depth != 0:
            continue
        kind = el.get("type")
        seen[kind] = seen.get(kind, 0) + 1
        loc = f"{kind}[{seen[kind]}]"
        top += 1
        if kind == "Chat":
            ps = parties(el, "Participants")
            files["chats"].write(
                json.dumps(
                    {
                        "id": el.get("id"),
                        "app": field(el, "Source"),
                        "participants": ps,
                        "deleted_state": el.get("deleted_state"),
                        **plain(el, loc, [top, 0], skip=("Messages",)),
                    }
                )
                + "\n"
            )
            for c in el:
                if t(c) == "multiModelField" and c.get("name") == "Messages":
                    for j, m in enumerate(c.findall(NS + "model"), 1):
                        row = message(m, el)
                        row["participants"] = ps
                        row.update(plain(m, f"{loc}/Messages[{j}]", [top, j]))
                        files["messages"].write(json.dumps(row, ensure_ascii=False) + "\n")
        elif kind == "InstantMessage":
            row = {**message(el), **plain(el, loc, [top, 0])}
            files["messages"].write(json.dumps(row, ensure_ascii=False) + "\n")
        elif kind in ("SMS", "MMS"):
            row = {**message(el), "model": kind, **plain(el, loc, [top, 0])}
            files["messages"].write(json.dumps(row, ensure_ascii=False) + "\n")
        elif kind == "Call":
            ps = parties(el, "Parties")
            files["calls"].write(
                json.dumps(
                    {
                        "kind": "call",
                        "id": el.get("id"),
                        "source_index": el.get("source_index"),
                        "deleted_state": el.get("deleted_state"),
                        "app": field(el, "Source"),
                        "time_utc": field(el, "TimeStamp"),
                        "direction": field(el, "Direction"),
                        "status": field(el, "Status"),
                        "type": field(el, "Type"),
                        "duration": field(el, "Duration"),
                        "parties": ps,
                        # explicit From and To parties, written only when the record has them
                        **{
                            k: v
                            for k, v in (("from", parties(el, "From")), ("to", parties(el, "To")))
                            if v
                        },
                        **plain(el, loc, [top, 0]),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        elif kind == "UserAccount":
            row = {"kind": "account", "id": el.get("id"), **plain(el, loc, [top, 0])}
            files["accounts"].write(json.dumps(row, ensure_ascii=False) + "\n")
        elif kind == "Contact":
            entries = []
            for c in el:
                if t(c) == "multiModelField" and c.get("name") == "Entries":
                    entries = [
                        {"category": field(e, "Category"), "value": field(e, "Value")}
                        for e in c.findall(NS + "model")
                    ]
            files["contacts"].write(
                json.dumps(
                    {
                        "kind": "contact",
                        "id": el.get("id"),
                        "source_index": el.get("source_index"),
                        "app": field(el, "Source"),
                        "name": field(el, "Name"),
                        "entries": entries,
                        **plain(el, loc, [top, 0]),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        el.clear()
    for f in files.values():
        f.close()


if __name__ == "__main__":
    main()
