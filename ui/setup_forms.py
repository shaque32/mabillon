"""What the forms of Set up and run (ui/setup_page.py) record, and what they answer: a paragraph's
claims accepted in one press, who used each phone, what the document calls the phones, where the AI
runs, and a file that was added or refused. ui/app.py hands each form here with the open case and
the examiner; a form that records more than one thing comes inside one transaction (core/db.py
together), so all of it is recorded, or nothing.

A refused form comes back once, filled in, with what is wrong said again at its field (`kept`,
`Refused`): never with the AI key or a passphrase in it."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping
from zoneinfo import ZoneInfo

from core import pipeline
from core.audit.invariants import FORBIDDEN_WORDS
from core.casework.cases import Imported, source_counts
from core.casework.cloud import MINOR_CONTENT, models
from core.contracts import ClaimStatus
from core.identity import phone_users
from core.ingest import coverage as import_coverage
from core.review import actions, as_shown, device_names
from core.review.actions import ReviewError
from core.zones import recorded_spans, stated_zone
from ui import parts as k
from ui import setup_claims, setup_files, setup_phones
from ui import standing as S
from ui.setup_case import Refused, at, first

# the forms a refusal is said again in, filled in as they were, and what is never kept of one: a
# form of passphrases comes back with nothing but the reason
KEPT = frozenset(
    {
        "/cloud/case",
        "/case/backup",
        "/case/encrypt",
        "/case/passphrase",
        "/case/recovery/new",
        "/device/names",
        "/device/zone",
        "/event/add",
        "/stipulate",
    }
)
_NEVER = frozenset({"token", "for_case", "next", "then", "api_key"}) | frozenset(
    {"passphrase", "passphrase2", "current", "new", "new2"}
)
SEE_TOP = "The line at the top of the page says what is wrong."
# how a form of several phones names its fields: "person.dev:item1"
_PERSON, _ZONE, _NAMES = "person.", "zone.", "names."
# what goes with a name: who that is, whom the page asked about, and the user it showed
_WHO, _ASKED, _USER = "who.", "asked.", "user."


# step 2 is long, and so is step 4 with several phones, so the line at the top leads to the field a
# refusal is about: these of step 2, or one phone's ("zone.dev:item1")
_FIELDS = {
    "mode": ("Go to the choice", "where"),
    "model": ("Go to the Claude models", "claude"),
    "allowed": ("Go to your statement", "statement"),
    "api_key": ("Go to the key", "aikey"),
}


class FieldError(ReviewError):
    """A refusal that one field can put right. fields: what the form holds of its own when it
    comes back, such as a question it did not ask before."""

    def __init__(self, field: str, words: str, fields: Mapping[str, str] | None = None) -> None:
        super().__init__(words)
        self.field, self.fields = field, dict(fields or {})

    @property
    def link(self) -> tuple[str, str]:
        """The way to that field, as a message's one link."""
        if self.field in _FIELDS:
            words, id = _FIELDS[self.field]
            return words, f"{at(S.AI)}#{id}"
        if self.field.startswith(_NAMES):
            return "Go to the names", f"{at(S.PHONES)}#names"
        return "Go to the phone", f"{at(S.PHONES)}#dev-{self.field.partition('.')[2]}"


def kept(path: str, form: Mapping[str, str], err: Exception) -> dict[str, str] | None:
    """A refused form as it was filled in, and what was wrong with it. None for a form that only
    the line at the top answers."""
    if path not in KEPT:
        return None
    typed = {name: value for name, value in form.items() if name not in _NEVER}
    field = ""
    if isinstance(err, FieldError):
        field, typed = err.field, typed | err.fields
    return {**typed, "form": path, "field": field, "why": _sentence(str(err))}


def _sentence(why: str) -> str:
    """A refusal as it stands at a field. A name with a word Mabillon never prints is only labelled
    in the line at the top (core/report/record_names.py), so such a refusal points there."""
    if FORBIDDEN_WORDS.search(why):
        return SEE_TOP
    return first(why) + ("" if why.endswith((".", "?", ".)")) else ".")


def onward(form: Mapping[str, str]) -> str:
    """Where a form goes once it is recorded (setup_case.on); "" for one that stays on its page."""
    to = form.get("then", "")
    return to if to.startswith("/setup") else ""


def to_apply(conn: sqlite3.Connection) -> str:
    """What brings a change to who used a phone, or to its time zone, into the verdicts of an audit
    that finished: only another audit, since the searches and the checks read both
    (core/review/status.py changed_since_audit). "" before any, which reads them anyway."""
    if pipeline.latest_attempt(conn) is not None:  # it stopped, and reads them when it goes on
        return " It applies when the audit goes on."
    if pipeline.last_run(conn) is None:
        return ""
    return " Run the audit again to apply it."


# ---------------------------------------------------------------- where the AI runs


def check_place(form: Mapping[str, str]) -> bool:
    """Whether the form chooses the cloud, once it says all it must. Refused, nothing is saved."""
    mode, minor = form.get("mode", ""), form.get("csam") == "1"
    if minor and not mode:
        return False  # the box's own words: this case then runs only on this computer
    if mode not in ("fast", "local"):
        raise FieldError(
            "mode",
            "choose where this case's AI runs: in the cloud or on this computer. Nothing was "
            "saved.",
        )
    if mode == "local":
        return False
    if minor:
        raise FieldError(
            "mode",
            f"a case that concerns {MINOR_CONTENT} never uses cloud AI: choose on this computer. "
            "Nothing was saved.",
        )
    if form.get("allowed") != "1":
        raise FieldError(
            "allowed",
            "the cloud needs your statement: tick it if all of it is true for this case, or choose "
            "on this computer. Nothing was saved.",
        )
    return True


def check_model(form: Mapping[str, str]) -> str | None:
    """The Claude model the form names. None: it asked for none."""
    model = form.get("model") or None
    if model is not None and model not in models():
        raise FieldError(
            "model", "choose one of the Claude models the page lists. Nothing was saved."
        )
    return model


def check_key(key: str) -> str:
    """An AI key as pasted, if it can be one."""
    if not re.fullmatch(r"sk-ant-\S{13,}", key):
        raise FieldError(
            "api_key",
            "this is not an Anthropic key. A key starts with sk-ant- and has no spaces. Paste it "
            "again.",
        )
    return key


# ---------------------------------------------------------------- a paragraph's claims


def accept_claims(
    conn: sqlite3.Connection, form: Mapping[str, str], actor: str
) -> tuple[str, tuple[str, str]]:
    """Accept, as written, the claims of one paragraph that its page listed, each logged on its
    own. One that waits to be decided on its own, or no longer waits, is left as it is. Returns the
    answer and the way back to the paragraph."""
    c = setup_claims.read(conn)
    p = c.by_id.get(form.get("paragraph", ""))
    if p is None:
        raise ReviewError("this case has no such paragraph")
    waiting = c.open_in(p.first.id)
    listed = [i for i in form.get("claims", "").split(",") if i in waiting]
    if not listed:
        raise ReviewError("none of these claims is still waiting")
    alone = [i for i in listed if i in c.held]
    if len(alone) == len(listed):
        raise ReviewError(f"decide {k.listed(map(c.name, alone))} one by one")
    for id in listed:
        if id not in alone:
            actions.set_claim_status(conn, id, ClaimStatus.ACCEPTED, actor)
    done = f"Paragraph {setup_claims.label(p)}: "
    done += f"{k.count(len(listed) - len(alone), 'claim')} accepted."
    if alone:
        done += f" Decide {k.listed(map(c.name, alone))} one by one."
    return done, ("Go back", setup_claims.address(p))


# ---------------------------------------------------------------- the phones


def _by_phone(conn: sqlite3.Connection, form: Mapping[str, str], prefix: str) -> dict[str, str]:
    """What the form gives each phone, by the phone's id."""
    given = {f[len(prefix) :]: said for f, said in form.items() if f.startswith(prefix)}
    if not given and "device" in form:  # a form of one phone's own
        given = {form["device"]: form.get(prefix[:-1], "")}
    known = {id for (id,) in conn.execute("SELECT id FROM devices")}
    if not given.keys() <= known:
        raise ReviewError("this case has no such phone")
    return given


def check_zone(phone: str, zone: str) -> None:
    """A phone's time zone as typed, if it names a place."""
    try:
        ZoneInfo(zone.strip())
        place = "/" in zone.strip()
    except (KeyError, ValueError, OSError):  # OSError: "America", the folder of its zones
        place = False
    if not place:
        raise FieldError(
            f"{_ZONE}{phone}",
            "enter the zone as a place name, such as America/New_York, not an abbreviation",
        )


def say_of_phones(conn: sqlite3.Connection, form: Mapping[str, str], actor: str) -> str:
    """Record who used each phone the form names a person for, and the time zone it gives a phone
    whose report records none. A field left empty records nothing. Says how the claims write each
    name; "" when the form gave nothing."""
    own = "device" in form  # one phone's own form ("Change the name") has to give a name
    given = {id: " ".join(name.split()) for id, name in _by_phone(conn, form, _PERSON).items()}
    if not given:
        raise ReviewError("this case has no such phone")
    named = {id: name for id, name in given.items() if name or own}
    zones = {} if own else {id: z for id, z in _by_phone(conn, form, _ZONE).items() if z.strip()}
    for id, name in named.items():
        if len(name) > 120 or not re.search(r"\w", name):
            raise FieldError(
                f"{_PERSON}{id}", "enter the person's full name, in up to 120 characters"
            )
    phones = {p.id: p for p in setup_phones.phones(conn)}
    for id, zone in zones.items():
        check_zone(id, zone)
        if stated_zone(phones[id].zone) or id in recorded_spans(conn):  # another file since
            raise FieldError(
                f"{_ZONE}{id}",
                f"the report of the {phones[id].short} records its own time zone, so none can be "
                "given here. Nothing was saved.",
            )
    if not named and not zones:
        return ""
    for id, zone in zones.items():
        actions.set_device_zone(conn, id, zone, actor, shown_file=form.get(f"file.{id}"))
    _name_users(conn, form, named, phones, actor)
    before, phones = phones, {p.id: p for p in setup_phones.phones(conn)}  # as just said of them
    found: dict[str, None] = {}
    unused: dict[str, None] = {}
    any_claim = conn.execute("SELECT 1 FROM claims LIMIT 1").fetchone() is not None
    for id in named:
        name = phones[id].person
        written, n, alone = setup_phones.named_in_claims(conn, phones[id])
        if n and alone:
            found[f"{written or name} in {k.count(n, 'claim')} is {name}"] = None
        elif any_claim and not n:
            unused[f"No claim uses the name {name}."] = None
        else:  # where the name fits somebody else too, the step says so
            found[f"{name} used the {phones[id].short}"] = None
    read = [f"Times on the {phones[id].short} are read in {z.strip()}." for id, z in zones.items()]
    stays = {
        f"What you confirmed for {was.person} stays with them.": None
        for id in named
        if (was := before[id]).used
        and was.user != phones[id].user
        and phone_users.holds(conn, was.user)
    }
    said = " ".join(
        ["Saved." if not found else f"Saved. {', '.join(found)}.", *unused, *stays, *read]
    )
    if FORBIDDEN_WORDS.search(said):  # the phone's own line cites the name
        said = "Saved."
    return said + to_apply(conn)


def _name_users(
    conn: sqlite3.Connection,
    form: Mapping[str, str],
    named: Mapping[str, str],
    phones: Mapping[str, setup_phones.Phone],
    actor: str,
) -> None:
    """Record each phone's user. A name that does not tell who it is is asked about first
    (core/identity/phone_users.py question), for every phone at once, and then nothing is saved."""
    seen, who, asked = (_beside(form, prefix) for prefix in (_USER, _WHO, _ASKED))
    for id in named:
        if id in seen and seen[id] != as_shown.of_user(conn, id):
            raise FieldError(
                f"{_PERSON}{id}",
                f"who used the {phones[id].short} changed after the page opened. Read it as it "
                "stands now, then save again.",
                {_field(form, _WHO, id): "", _field(form, _ASKED, id): ""},
            )
    ask: dict[str, str] = {}
    first, why = "", ""
    for id, name in named.items():
        q = phone_users.question(conn, id, name)
        chosen, shown = who.get(id, ""), setup_phones.asked(asked.get(id, ""))
        said = q.answer(chosen, [x.person_id for x in shown])
        if said is not None:
            actions.stipulate_device_owner(
                conn, id, said.name, actor, person_id=said.person_id, apart_from=said.apart_from
            )
            continue
        others = [x for x in q.people if x.here != "confirmed"]
        ask[_field(form, _ASKED, id)] = setup_phones.to_ask(q.people if q.open or others else ())
        ask[_field(form, _WHO, id)] = ""
        if not first:
            first = id
            why = "choose what changes: only the name, or the person"
            if others:
                why = "this name could mean somebody already named in this case. Say who it is."
            elif not q.open:
                why = (
                    "the name and the person you chose do not go together. Check the name, then "
                    "save again."
                )
    if ask:
        raise FieldError(f"{_PERSON}{first}", why, ask)


def _beside(form: Mapping[str, str], prefix: str) -> dict[str, str]:
    """What the form sends beside each phone's name, by the phone's id."""
    if "device" in form:
        return {form["device"]: form[prefix[:-1]]} if prefix[:-1] in form else {}
    return {f[len(prefix) :]: said for f, said in form.items() if f.startswith(prefix)}


def _field(form: Mapping[str, str], prefix: str, id: str) -> str:
    return prefix[:-1] if "device" in form else f"{prefix}{id}"


def name_phones(conn: sqlite3.Connection, form: Mapping[str, str], actor: str) -> list[str] | None:
    """Record what the document calls each phone, for the phones whose names changed. Returns the
    names now kept for those; None when nothing changed."""
    had = device_names.logged_names(conn)
    given = {
        id: [" ".join(n.split()) for n in said.split(",") if n.strip()]
        for id, said in _by_phone(conn, form, _NAMES).items()
    }
    if not given:
        raise ReviewError("this case has no such phone")
    changed = [id for id, names in given.items() if names != had.get(id, [])]
    if not changed:
        return None
    # a name moved from one phone to another leaves the first before the second takes it
    changed.sort(key=lambda id: not set(given[id]) <= set(had.get(id, [])))
    out: list[str] = []
    for id in changed:
        try:
            out += actions.name_device(conn, id, given[id], actor)
        except ReviewError as err:
            why = re.sub(r" \(dev:[^()]*\)$", "", str(err))  # the phone's name says which it is
            if len(changed) > 1:
                why += ". Nothing was saved"
            raise FieldError(f"{_NAMES}{id}", why) from err
    return out


# ---------------------------------------------------------------- a file, added or refused


def imported(conn: sqlite3.Connection, got: Imported, kind: str) -> str:
    """What the import of a file read. Its SHA-256 and what is worth a look stand with the file."""
    said = _document(conn, got) if kind == "govdoc" else _report(conn, got)
    # a copy in an encrypted case that kept its name (core/casework/cases.py) is said nowhere else
    _, kept_name, more = got.summary.partition(". The copy in the case's inputs folder")
    return said + (f" The copy in the case's inputs folder{more}." if kept_name else "")


def _document(conn: sqlite3.Connection, got: Imported) -> str:
    n = conn.execute(
        "SELECT COUNT(DISTINCT p.para_no) FROM govdoc_paragraphs p JOIN govdocs g"
        " ON g.id = p.govdoc_id WHERE g.source_id = ?",
        (got.source_id,),
    ).fetchone()[0]
    said = f"Imported {got.file_name}: {k.count(n, 'paragraph')}."
    if parts := setup_files.left_out(conn, got.source_id):
        one = len(parts) == 1 and parts[0].startswith("1 ")
        said += (
            f" {k.listed(parts)} {'was' if one else 'were'} left out, and the audit log lists "
            f"{'it' if one else 'them'}."
        )
    held = conn.execute("SELECT 1 FROM sources WHERE kind != 'govdoc' LIMIT 1").fetchone()
    return said if held is not None else f"{said} Next: a phone report."


_READ = re.compile(r"(Unverified format\. )?Imported (.+? read) from [\d,]+ \w+(?: types?)?(.*)")


def _report(conn: sqlite3.Connection, got: Imported) -> str:
    """The import's headline (core/ingest/coverage.py), with the records it made: "all 959 rows
    read, 956 records. Nothing needs review."."""
    n = source_counts(conn).get(got.source_id, 0)
    c = import_coverage.summary(conn, got.source_id)
    m = _READ.fullmatch(c.headline) if c is not None else None
    if m is None:
        more = f" {c.headline}" if c is not None else ""
        return f"Imported {got.file_name}: {k.count(n, 'record')}.{more}"
    untested, read, rest = m.groups()
    # a report that counts records, not rows, has said so already
    made = "" if "record" in read else f", {k.count(n, 'record')}"
    return (
        f"Imported {got.file_name}: {'unverified format, ' if untested else ''}{read}{made}{rest}"
    )


# what a reader raises for a file that is not what its ending says, or is locked with a password
_UNREAD = frozenset({"BadZipFile", "InvalidFileException", "PdfminerException"})


def refused(kind: str, file: str, err: Exception) -> tuple[Refused, str]:
    """A file that was not added: what stands at its field, and the line at the top."""
    why = str(err)
    unread = "[Content_Types].xml" in why or "is not a readable PDF" in why
    if unread or type(err).__name__ in _UNREAD:
        return Refused(kind, file, "", True), f"Mabillon cannot open {file}."
    if "password protected" in why:
        why += ". Save it without a password, then choose it again"
    here = why
    if file:  # its name stands right over the reason
        here = why.removesuffix(f", as {file}").replace(file, "the file")
    return Refused(kind, file, _sentence(here)), why
