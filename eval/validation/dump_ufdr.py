"""Independent dump of a Cellebrite report.xml (ElementTree only, never Mabillon's importer).

The validation keys cite records by this dump's source_index (eval/validation/PREREGISTERED.md);
it made the iOS 15 dump in project files, and the scorer's test runs it on synthetic packages.
It imports nothing from core/ on purpose.

Usage: python3 -I -m eval.validation.dump_ufdr <report.xml> <out_dir> [--import-check]
Writes messages.jsonl (chat messages, and standalone instant messages, SMS and MMS; a standalone
SMS or MMS row says which in "model"), calls.jsonl, contacts.jsonl, chats.jsonl and
accounts.jsonl (the phone's own UserAccount records).
Every row keeps the model id and source_index so a key can cite the record.
Only top-level records are written; a model nested in another is read as part of its holder.

With --import-check (eval/validation/import_check.py passes it), records are chosen as the
importer chooses them (a model right under decodedData's modelType, typed by it when it has no
type of its own; a chat's messages from any field named messages in any case or holding message
models), and each row also carries:
- "order": [n, j], its place in the file: the n-th top-level model, and j the message's place
  in its chat (0 for a top-level record);
- "locator": its place in report.xml, 1-based in document order per model type across the
  file's top-level models (`Call[4]`, `SMS[12]`), and a chat's message by its place in the
  chat's Messages field (`Chat[3]/Messages[17]`);
- "fields": every simple field of the model, by name as written, with its first value's text
  exactly as written ("" for an empty value, None for a field with no value);
- "attrs": the model's attributes (id, deleted_state...);
- "models": every model field, by name as written (Parties, From, To, Entries, Attachments,
  an embedded message...): "many" for a multiModelField, "one" for a modelField, each model
  with its type, "fields", its own "models", and its id, deleted_state, file_id and any
  mark that it was carved or decoded with less than high confidence ("attrs") when it has any;
- "labels": every value of its Labels fields, when it has any;
- "embedded": the model id of each message embedded in it, in the order written.
Three more files are written: files.jsonl, each tagged file's id with its Local Path (None when the
package gives it two); types.json, how many top-level models of each type the file holds, read
here or not; and about.json, what the report says of itself: each extractionInfo's attributes, and
every metadata item (its name and text, in the order written, those of a tagged file left out).
These are read here from the XML alone, never from Mabillon's importer.
"""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

NS = "{http://pa.cellebrite.com/report/2.0}"
MESSAGE_TYPES = {"InstantMessage", "Message", "SMS", "MMS"}  # message models a chat holds
# attributes kept of a model in a record: its marks, and what says how it was recovered
KEPT = ("id", "deleted_state", "deleted", "file_id", "carved", "iscarved")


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
    """Every simple field, by name as written: its first value's text as written ("" for an
    empty value, None for a field with no value). Of a field written twice, the first that is not
    blank (else the first with a value)."""
    out = {}
    for c in m:
        if t(c) != "field":
            continue
        name = c.get("name")
        if name is None:
            continue
        v = c.find(NS + "value")
        value = None if v is None else (v.text or "")
        if out.get(name) is None or (not out[name].strip() and (value or "").strip()):
            out[name] = value
    return out


def further(m):
    """Name (lower case) -> every value, in the order written, of a simple field written twice:
    each field's first value, as `fields` reads it."""
    out = {}
    for c in m:
        v = c.find(NS + "value") if t(c) == "field" else None
        if v is not None:
            out.setdefault((c.get("name") or "").lower(), []).append(v.text or "")
    return {n: vs for n, vs in out.items() if len(vs) > 1}


def labels(m):
    """Every value of a model's Labels fields (a multiField, or a simple one)."""
    return [
        v.text or ""
        for c in m
        if t(c) in ("field", "multiField") and (c.get("name") or "").lower() == "labels"
        for v in c.findall(NS + "value")
    ]


def kept(m):
    return {
        k: v
        for k, v in m.attrib.items()
        if (v and k.lower() in KEPT)
        or (k.lower() == "decoding_confidence" and v.strip().lower() != "high")
    }


def models(m, skip=()):
    """Every model field but `skip` (lower case), by name as written: "many", the models of
    its multiModelFields, and "one", those of its modelFields, each in the order written, one
    written twice included, and where a record has both, "all" of them in order; each model with
    its type, fields (and any written twice), model fields and, where several fields have the
    name, its place (in a list or not, then the field's)."""
    out, written = {}, {}
    named = [(c.get("name") or "").lower() for c in m if t(c) in ("multiModelField", "modelField")]
    for at, c in enumerate(m):
        tag = t(c)
        name = c.get("name") or ""
        if tag not in ("multiModelField", "modelField") or name.lower() in skip:
            continue
        ms = [
            {
                "type": x.get("type"),
                "fields": fields(x),
                "models": models(x),
                **({"further": again} if (again := further(x)) else {}),
                **({"labels": said} if (said := labels(x)) else {}),
                **({"attrs": said} if (said := kept(x)) else {}),
                **(
                    {"place": [tag == "multiModelField", at]}
                    if named.count(name.lower()) > 1
                    else {}
                ),
            }
            for x in c.findall(NS + "model")
        ]
        slot = out.setdefault(name, {"many": None, "one": None})
        if tag == "multiModelField":
            slot["many"] = (slot["many"] or []) + ms
        elif ms:
            slot["one"] = (slot["one"] or []) + ms
        written.setdefault(name, []).extend(ms)
    for name, slot in out.items():
        if slot["many"] and slot["one"]:
            slot["all"] = written[name]  # both kinds of field: their models in order
    return out


def embedded(m):
    """The model id of each message embedded in this one: every model of every field named
    EmbeddedInstantMessage (any case, either kind of model field), in the order written."""
    return [
        {"id": x.get("id")}
        for c in m
        if t(c) in ("multiModelField", "modelField")
        and (c.get("name") or "").lower() == "embeddedinstantmessage"
        for x in c.findall(NS + "model")
    ]


def plain(m, locator, order, skip=()):
    """The keys every row carries for the import check."""
    return {
        "locator": locator,
        "order": order,
        "attrs": dict(m.attrib),
        "fields": fields(m),
        "further": further(m),
        "models": models(m, skip),
        **({"labels": said} if (said := labels(m)) else {}),
        "embedded": embedded(m),
    }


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


def local_paths(el):
    """The Local Path items of a tagged file."""
    return [
        x.text.strip()
        for x in el.iter()
        if t(x) == "item"
        and "".join(ch for ch in (x.get("name") or "").lower() if ch.isalnum()) == "localpath"
        and (x.text or "").strip()
    ]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    src, out = Path(argv[0]), Path(argv[1])
    # the import check's keys (locator, order, attrs, fields, models, embedded) only when it
    # asks: they make every row several times larger, and the Hickman scorer holds every row
    # and its record selection, which follows the importer; without the flag the rows are
    # exactly those the validation keys cite (a model at depth 0 by its own type; a chat's
    # messages from its field named exactly Messages)
    full = "--import-check" in argv[2:]
    keys = plain if full else (lambda *_a, **_k: {})
    out.mkdir(parents=True, exist_ok=True)
    files = {
        k: open(out / f"{k}.jsonl", "w", encoding="utf-8")
        for k in ("messages", "calls", "contacts", "chats", "accounts")
    }
    depth = 0
    seen = {}  # top-level models read so far per type, for the locator
    top = 0  # top-level models read so far
    path = []  # (tag, type attribute) of each open element
    tagged = {}  # a tagged file's id -> its Local Path, None when it is given two
    about = {"extractions": [], "items": []}  # what the report says of itself
    # Public test packages only; Python's expat resolves no external entities.
    for ev, el in ET.iterparse(src, events=("start", "end")):  # noqa: S314
        if ev == "start":
            path.append((t(el), el.get("type")))
            if t(el) == "model":
                depth += 1
            continue
        path.pop()
        if full and t(el) == "file" and path and path[-1][0] == "taggedFiles":
            for at in local_paths(el) if el.get("id") else ():
                if tagged.setdefault(el.get("id"), at) != at:
                    tagged[el.get("id")] = None
            el.clear()
            continue
        if full and t(el) in ("extractionInfo", "item"):
            if not {"decodedData", "taggedFiles"} & {tag for tag, _type in path}:
                if t(el) == "item":
                    about["items"].append([el.get("name") or "", "".join(el.itertext())])
                else:
                    about["extractions"].append(dict(el.attrib))
        if t(el) != "model":
            continue
        depth -= 1
        if depth != 0:
            continue
        # a record is a model right under decodedData's modelType; a model without a type
        # takes its modelType's (with --import-check, as the importer reads them)
        under = len(path) >= 2 and path[-1][0] == "modelType" and path[-2][0] == "decodedData"
        if full and not under:
            el.clear()
            continue
        kind = (el.get("type") or path[-1][1]) if full else el.get("type")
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
                        **keys(el, loc, [top, 0], skip=("messages",)),
                    }
                )
                + "\n"
            )
            # a chat's messages: the models of its Messages field (any case), and any message
            # model in another of its fields, numbered per field name as written
            per_field, k = {}, 0
            for c in el:
                if t(c) != "multiModelField":
                    continue
                fname = c.get("name") or ""
                for m in c.findall(NS + "model"):
                    if not full and fname != "Messages":
                        continue
                    if fname.lower() != "messages" and m.get("type") not in MESSAGE_TYPES:
                        continue
                    per_field[fname] = per_field.get(fname, 0) + 1
                    k += 1
                    row = message(m, el)
                    row["participants"] = ps
                    row.update(keys(m, f"{loc}/{fname}[{per_field[fname]}]", [top, k]))
                    files["messages"].write(json.dumps(row, ensure_ascii=False) + "\n")
        elif kind == "InstantMessage":
            row = {**message(el), **keys(el, loc, [top, 0])}
            files["messages"].write(json.dumps(row, ensure_ascii=False) + "\n")
        elif kind in ("SMS", "MMS"):
            row = {**message(el), "model": kind, **keys(el, loc, [top, 0])}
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
                        **keys(el, loc, [top, 0]),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        elif kind == "UserAccount":
            row = {"kind": "account", "id": el.get("id"), **keys(el, loc, [top, 0])}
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
                        **keys(el, loc, [top, 0]),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        el.clear()
    for f in files.values():
        f.close()
    if full:
        with open(out / "files.jsonl", "w", encoding="utf-8") as f:
            for fid, at in tagged.items():
                f.write(json.dumps({"id": fid, "path": at}, ensure_ascii=False) + "\n")
        (out / "types.json").write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
        (out / "about.json").write_text(json.dumps(about, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
