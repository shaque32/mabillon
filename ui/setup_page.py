"""Set up and run (/setup): the files, where the AI runs, the claims, who used each phone and
the audit."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter

from core import pipeline
from core.claims import guard as claim_guard
from core.claims.left_out import LeftOut, left_out, unwritten_names, waits_alone
from core.contracts import (
    Claim,
    StipulationStatus,
)
from core.ingest import coverage as import_coverage
from core.ingest import tested
from core.report.fmt import e, q, typed, value
from core.report.html import (
    COVERAGE,
    EXTRACTION,
    SOURCE_KIND,
    format_notice,
    sources,
)
from core.review import device_names
from core.review.status import (
    ClaimState,
    _where,
    claim_name,
    queue,
)
from core.zones import ZONE_CHANGED, given_zones, recorded_spans, set_aside_zones
from ui import records as screen_records
from ui.cases_page import PASSPHRASE_HINT
from ui.icons import icon
from ui.pages import (
    _FOLD,
    GROUPS,
    NO_ENTER,
    Page,
    _drawn_open,
    _group_icon,
    _n,
    _select,
    _vcls,
    _verdict_group,
    link,
    name_form,
    read_more,
)


def _identities_step(conn: sqlite3.Connection) -> str:
    """One line on the set-up page: the people the document names, beyond the phone owners."""
    added = conn.execute(
        "SELECT COUNT(*) FROM persons WHERE id NOT IN (SELECT person_id FROM stipulations)"
    ).fetchone()[0]
    by = dict(conn.execute("SELECT status, COUNT(*) FROM identity_links GROUP BY status"))
    return (
        f"<p><strong>Other people the document names:</strong> {added} added; "
        f"{by.get('confirmed', 0)} link(s) confirmed, {by.get('proposed', 0)} proposed. "
        "<a href='/identities'>Open Identities</a></p>"
    )


def _devices(conn: sqlite3.Connection, page: Page, back: str, heading: bool = True) -> str:
    devices = list(conn.execute("SELECT id, label, model, source_id FROM devices ORDER BY id"))
    stips = {s.subject_id: s for s in pipeline.load_stipulations(conn)}
    named = device_names.logged_names(conn)
    given = given_zones(conn)
    changed_zone = recorded_spans(conn)
    set_aside = set_aside_zones(conn)
    no_zone = {
        did for (did,) in conn.execute("SELECT id FROM devices WHERE coalesce(timezone, '') = ''")
    }
    out = [
        ("<h2>Devices and stipulations</h2>" if heading else "")
        + "<p class='muted'>A stipulation you make, not a finding. Every report lists it as a "
        "limitation.</p>"
        "<table class='tidy'><thead><tr><th>Device</th><th>Source</th><th>Stipulated user</th>"
        "<th>Change</th><th>Document names</th></tr></thead>"
    ]
    for dev_id, label, model, source_id in devices:
        st = stips.get(dev_id)
        if st is not None and st.status == StipulationStatus.CONFIRMED:
            by = typed(screen_records.by(st.decided_by))
            who = f"{q(st.statement)}<br><span class='muted'>Stipulated by {by}</span>"
            withdraw = page.form(
                "/stipulation/withdraw",
                f"<input type='hidden' name='id' value='{e(st.id)}'>"
                "<button type='submit'>Withdraw</button>",
                "inline",
                back,
                f"dev-{dev_id}",
            )
        else:
            who = "<span class='muted'>none</span>" + (
                " (withdrawn)" if st is not None and st.status == StipulationStatus.REJECTED else ""
            )
            withdraw = ""
        stipulate = page.form(
            "/stipulate",
            f"<input type='hidden' name='device' value='{e(dev_id)}'>"
            "<input type='text' name='person' required maxlength='120' placeholder='Person'>"
            "<button type='submit'>Stipulate</button>",
            "inline",
            back,
            f"dev-{dev_id}",
        )
        # With a stipulation in place, Withdraw comes first and naming someone else folds away.
        change = (
            f"<div class='row-actions'>{withdraw}</div>"
            f"<details><summary>Name someone else</summary>"
            f"<div class='row-actions'>{stipulate}</div></details>"
            if withdraw
            else f"<div class='row-actions'>{stipulate}</div>"
        )
        names = page.form(
            "/device/names",
            f"<input type='hidden' name='device' value='{e(dev_id)}'>"
            f"<input type='text' name='names' maxlength='400' placeholder='TARGET PHONE'"
            f" value='{e(', '.join(named.get(dev_id, [])))}'>"
            "<button type='submit'>Save names</button>",
            "inline",
            back,
            f"dev-{dev_id}",
        )
        if dev_id in changed_zone:
            # The import found the phone changed zone: no one zone may be given (core.zones).
            why = ZONE_CHANGED[0].upper() + ZONE_CHANGED[1:]
            names += f"<p class='muted'>No time zone can be given. {e(why)}.</p>"
            if dev_id in set_aside:
                zone, by, at = set_aside[dev_id]
                names += (
                    f"<p class='muted'>The zone {e(zone)} that {e(by)} gave on {e(at)} is set "
                    "aside and not read.</p>"
                )
        elif dev_id in no_zone:
            # The extraction records no zone: the expert may give one, or no time range on
            # the phone can be read.
            names += page.form(
                "/device/zone",
                f"<input type='hidden' name='device' value='{e(dev_id)}'>"
                "<input type='text' name='zone' maxlength='60' placeholder='America/New_York'"
                f" value='{e(given.get(dev_id, ('',))[0])}'>"
                "<button type='submit'>Save time zone</button>",
                "inline",
                back,
                f"dev-{dev_id}",
            )
        # The model line is left out when the label already is the model.
        shown_model = "" if not model or model == label else f"<br>{q(model)}"
        out.append(
            f"<tr id='dev-{e(dev_id)}'><td class='dev'>{q(label)}{shown_model}<br>"
            f"<span class='mono muted'>{e(dev_id)}</span></td>"
            f"<td class='mono' data-label='Source'>{e(source_id)}</td>"
            f"<td data-label='Stipulated user'>{who}</td>"
            f"<td class='controls'>{change}</td>"
            "<td class='controls' data-label='Document names'>"
            f"<div class='row-actions'>{names}</div></td></tr>"
        )
    out.append("</table>")
    if not devices:
        out.append("<p class='muted'>No devices imported.</p>")
    out.append(_device_notes(conn))
    return "".join(out)


def _digits(number: str) -> str:
    """A phone number compared by its last ten digits (+1 212 555 0111 and 2125550111 match)."""
    d = re.sub(r"\D", "", number)
    return d[-10:] if len(d) >= 10 else ""


def _device_notes(conn: sqlite3.Connection) -> str:
    """Two cheap checks on the phones, as notes, never merges: two reports that list the same
    number as the phone's own (the same handset in two formats, or two handsets that shared a
    SIM), and a document whose phone numbers match none of the phones' own numbers."""
    own: dict[str, set[str]] = {}
    files = dict(
        conn.execute("SELECT d.id, s.file_name FROM devices d JOIN sources s ON s.id = d.source_id")
    )
    for dev, ident in conn.execute(
        "SELECT device_id, identifier FROM accounts WHERE device_id IS NOT NULL"
    ):
        d = _digits(ident or "")
        if d:
            own.setdefault(dev, set()).add(d)
    notes = []
    devs = sorted(own)
    for i, a in enumerate(devs):
        for b in devs[i + 1 :]:
            if own[a] & own[b]:
                notes.append(
                    f"The phones in {q(files.get(a, a))} and {q(files.get(b, b))} list the same "
                    "number as their own. They may be one handset in two report formats (or two "
                    "handsets that shared a SIM). Mabillon keeps them apart: stipulate each, "
                    "the same way if they are one phone."
                )
    numbers = {
        _digits(m)
        for (text,) in conn.execute("SELECT text FROM govdoc_paragraphs")
        for m in re.findall(r"\+?\(?\d[\d\s().-]{8,}\d", text or "")
    } - {""}
    mine = set().union(*own.values()) if own else set()
    if numbers and mine and not numbers & mine:
        notes.append(
            "The government document gives phone numbers, and none of them is a number these "
            "phones list as their own. Check that the reports belong to this case (a number "
            "can also be missing from a report's own accounts)."
        )
    return "".join(f"<p class='note device-note'>{n}</p>" for n in notes)


def _records_note(conn: sqlite3.Connection, source_id: str, records: int) -> str:
    """Why Records differs from the rows the coverage line says were imported: rows kept as
    accounts are not records, and one row can hold several records (a contact's two numbers).
    Escaped text, "" when they match; Set up shows it in the file row's Read more."""
    row = conn.execute(
        "SELECT payload_json FROM source_coverage WHERE source_id = ?", (source_id,)
    ).fetchone()
    try:
        tables = json.loads(row[0]).get("tables", []) if row else []
    except (ValueError, AttributeError):
        return ""
    imported = sum(int(t.get("rows_imported") or 0) for t in tables)
    if not imported or imported == records:
        return ""
    accounts = sum(int(t.get("rows_imported") or 0) for t in tables if t.get("kind") == "accounts")
    parts = []
    if accounts:
        parts.append(f"{accounts} account row{'s' if accounts != 1 else ''} kept as accounts")
    extra = records - (imported - accounts)
    if extra > 0:
        parts.append(f"{extra} more from rows that hold two or more records (a contact's numbers)")
    elif extra < 0:
        parts.append(f"{-extra} row{'s' if extra != -1 else ''} not stored as records")
    return e("; ".join(parts))


# ---------------------------------------------------------------- set up and run


def _import_coverage(conn: sqlite3.Connection, source_id: str) -> tuple[str, str]:
    """What the import read and what it did not (core/ingest/coverage.py): the headline, then
    the items to review. Text from the report goes through q(). Returns (shown, folded): a clean
    import's headline ("Imported all ... Nothing needs review.") waits in the row's Read more;
    a headline that says the format is unverified, that rows or parts were not imported or that
    items wait for review stays in view, with its items."""
    s = import_coverage.summary(conn, source_id)
    if s is None:
        return "", ""
    clean = (
        not s.attention
        and not s.format_unverified
        and s.headline.startswith("Imported all ")
        and not s.headline.startswith("Imported all 0 ")  # nothing read is worth saying
        and "not imported" not in s.headline
    )
    if clean:
        return "", f"<p>{e(s.headline)}</p>"
    out = f"<br>{e(s.headline)}"
    if s.attention:
        lis = "".join(f"<li>{import_coverage.render(i, q, e)}</li>" for i in s.attention)
        out += f"<ul>{lis}</ul>"
    return out, ""


# The short form of an untested format notice that stays in view on a file's row: the
# notice's own opening words and its check step (core/ingest/tested.py), so it cannot drift
# from them. The whole notice, with the stated version and the file name, is in the row's fold.
UNTESTED_SHORT = (
    tested.NOT_TESTED.split(":", 1)[0] + ". " + tested.CHECK_STEP.strip()
)  # "Untested export format. Check results against the source tool."


# The model note's first sentence, which stays in view when the model has not been checked
# (ui/app.py writes the note); the rest of the note folds under it.
NOT_CHECKED = "Not checked yet."


def _date_order_choice(off: str) -> str:
    return (
        "<p><label>Date order "
        + _select(
            "date_order",
            "<option value=''>let Mabillon work it out</option>"
            "<option value='mdy'>month first (3/4 is 4 March)</option>"
            "<option value='dmy'>day first (3/4 is 3 April)</option>",
            off,
        )
        + "</label></p>"
    )


def _upload_form(
    page: Page, kind: str, label: str, accept: str, disabled: bool, hint: str = ""
) -> str:
    """multipart form; the token comes before the file so the server checks it first."""
    off = " disabled" if disabled else ""
    return (
        "<form method='post' action='/case/import' enctype='multipart/form-data' class='box'>"
        + NO_ENTER
        + f"<input type='hidden' name='token' value='{e(page.token)}'>"
        + page.case_field()
        + f"<input type='hidden' name='kind' value='{e(kind)}'>"
        f"<p><strong>{e(label)}</strong>"
        + (f"<br><span class='muted'>{e(hint)}</span>" if hint else "")
        + "</p>"
        + (_date_order_choice(off) if kind == "report" else "")
        + f"<input type='file' name='file' accept='{e(accept)}' required{off}> "
        f"<button type='submit'{off}>Import</button></form>"
    )


STEPS = (
    ("files", "Files"),
    ("claims", "Claims"),
    ("owners", "Who used each phone"),
    ("model", "The model"),
    ("run", "Run the audit"),
)


# A file's limit, as the chip a closed Files row keeps in view: the untested notice's own opening
# words (core/ingest/tested.py), so the chip cannot drift from the notice.
_UNTESTED_HEAD = tested.NOT_TESTED.split(":", 1)[0]  # "Untested export format"


UNTESTED_CHIP = "Limit: " + _UNTESTED_HEAD[0].lower() + _UNTESTED_HEAD[1:]


# The coverage limit's own words (core/report/html.py COVERAGE), as its chip
NO_ABSENCE = "cannot show absence"


NO_ABSENCE_CHIP = NO_ABSENCE[0].upper() + NO_ABSENCE[1:]


IMPORT_CHIP = "Import needs review"


# A stipulation's standing limit: the words of the sentence that opens the step
# ("A stipulation you make, not a finding."), short
STIPULATED_CHIP = "Stipulated, not a finding"


def _step_states(
    ready: list, model_ok: bool | None = None, local: bool = True
) -> dict[str, bool | None]:
    """Each set-up step as done (True), to do (False) or with nothing to say yet (None), from
    the readiness checks (core.casework.cases.readiness, by each check's step). `local`: the
    case runs on this computer (or has not chosen), so the local model's check counts for the
    model step."""

    def step(name: str) -> bool | None:
        oks = [r.ok for r in ready if getattr(r, "step", "") == name]
        return all(oks) if oks else None

    chosen = step("model")
    return {
        "files": step("files") or False,
        "claims": step("claims") or False,
        "owners": step("owners"),
        "model": model_ok if chosen is None else chosen and (model_ok is not False or not local),
    }


def _chips(*chips: str) -> str:
    """Limit chips for a step's closed row. Each chip is (text) or already markup."""
    return "".join(c for c in chips if c)


def _chip(text: str, mark: str = "", title: str = "") -> str:
    tip = f" title='{e(title)}'" if title else ""
    return f"<span class='chip'{tip}>{icon(mark) if mark else ''}{e(text)}</span>"


def _step(
    name: str,
    title: str,
    state: str,
    fact: str,
    body: str,
    chips: str = "",
    is_open: bool = False,
    fold: bool = True,
) -> str:
    """One step of the rail. `state`: "now" is the step that needs the examiner, drawn as the
    one raised card, always open. Every other step is one row that opens in place (a native
    fold): "done", "todo" (still to do, after the one that needs you) or "idle" (nothing to do
    yet). `fact` and `chips` are HTML: the row's key fact and the limits it keeps in view.
    `fold` False: the step never shuts. Outside its turn it is a quiet open card, not a row:
    the model step, whose two consent boxes stay in view in every state."""
    head = f"<h2 id='{e(name)}'>{e(title)}</h2>"
    if state == "now":
        return (
            f"<li class='step now'><div class='panel'><div class='phead'>"
            "<span class='node cur' role='img' aria-label='To do'></span>"
            f"{head}"
            + (f"<p class='fact'>{fact}</p>" if fact else "")
            + (f"<span class='chips'>{chips}</span>" if chips else "")
            + f"</div>{body}</div></li>"
        )
    node = {
        "done": f"<span class='node ok' role='img' aria-label='Done'>{icon('check')}</span>",
        "todo": "<span class='node wait' role='img' aria-label='To do'></span>",
    }.get(state, "<span class='node wait' role='img' aria-label='Not yet'></span>")
    if not fold:
        return (
            f"<li class='step card {state}'><div class='panel'><div class='phead'>{node}{head}"
            + (f"<p class='fact'>{fact}</p>" if fact else "")
            + (f"<span class='chips'>{chips}</span>" if chips else "")
            + f"</div>{body}</div></li>"
        )
    return (
        f"<li class='step row {state}'><details class='panel srow'{' open' if is_open else ''}>"
        f"<summary>{node}{head}<span class='fact'>{fact}</span>"
        + (f"<span class='chips'>{chips}</span>" if chips else "")
        + f"<span class='chev'>{icon('down')}</span></summary>"
        f"<div class='body'>{body}</div></details></li>"
    )


def _file_rows(
    conn: sqlite3.Connection, srcs: list, govdocs: dict, counts: dict[str, int]
) -> tuple[list[str], list[str], str]:
    """The Files step's rows, the hash table's rows, and the limit chips its closed row keeps
    in view: an untested export format, a report that cannot show absence, an import with
    something to review."""
    rows: list[str] = []
    hashes: list[str] = []
    untested = review = False
    absence: list[str] = []
    for nth, (sid, kind, fidelity, extraction, fname, sha, tool, tver, at) in enumerate(srcs, 1):
        when = f"<span class='when' title='{e(at)}'>Imported {e(at[:19].replace('T', ' '))} UTC"
        when += "</span>"
        if sid in govdocs:
            n = conn.execute(
                "SELECT COUNT(*) FROM govdoc_paragraphs p JOIN govdocs g ON g.id = p.govdoc_id"
                " WHERE g.source_id = ?",
                (sid,),
            ).fetchone()[0]
            rows.append(
                f"<li>{icon('doc')}<b>{q(fname)}</b><span class='num'>{_n(n, 'paragraph')}</span>"
                f"<div class='more'><span class='mono'>{e(sid)}</span>"
                f"<div>government document: {q(govdocs[sid][1])} ({e(govdocs[sid][2])})</div>"
                f"{when}</div></li>"
            )
        else:
            ext = {"unknown": ", extraction type not known", "not_applicable": ""}.get(
                extraction, f", {EXTRACTION.get(extraction, extraction).lower()} extraction"
            )
            what = (
                f"<div>{e(SOURCE_KIND.get(kind, kind))}{e(ext)}</div>"
                f"<div class='coverage made-by' title='{e(kind)}, {e(extraction)}'>Made by "
                f"{e(tool)} {e(tver or '')}</div>"
            )
            # One short line per limit stays in view (an untested format, a report that
            # cannot show absence, an import with something to review); the full notice,
            # a clean import's headline and the records note wait in the row's Read more.
            folded = []
            fc = tested.for_source(conn, sid)
            if fc is not None and not fc.tested:
                untested = True
                what += f"<p class='format-short'><strong>{e(UNTESTED_SHORT)}</strong></p>"
                folded.append(format_notice(fc))
            elif fc is not None:
                what += format_notice(fc)
            shown, quiet = _import_coverage(conn, sid)
            said = COVERAGE.get(fidelity, fidelity)
            if NO_ABSENCE in said.lower() and said not in absence:
                absence.append(said)
            cov = e(said) + shown
            folded.append(quiet)
            note = _records_note(conn, sid, counts.get(sid, 0))
            beside = ""
            if note and ("not stored as records" in note or shown):
                # rows the import dropped stay in view beside the count they explain, and
                # so does any note whose import headline is in view (it explains why the
                # count differs from that headline's)
                beside = f"<span class='muted rec-note'>{note}</span>"
            else:  # a clean import: rows kept as accounts, or a row holding two records
                folded.append(f"<p>{note}.</p>" if note else "")
            review = review or bool(shown) or "not stored as records" in (note or "")
            if any(folded):
                # numbered, so no two folds on the page read the same to a screen reader
                cov += read_more("", "".join(folded), f"about file {nth}")
            rows.append(
                f"<li>{icon('table')}<b>{q(fname)}</b>"
                f"<span class='num'>{_n(counts.get(sid, 0), 'record')}</span>"
                f"<div class='more'><span class='mono'>{e(sid)}</span>{beside}{what}"
                f"<div class='coverage'>{cov}</div>{when}</div></li>"
            )
        hashes.append(f"<tr><td>{q(fname)}</td><td class='mono hash'>{e(sha)}</td></tr>")
    chips = _chips(
        _chip(UNTESTED_CHIP, "flask", UNTESTED_SHORT) if untested else "",
        _chip(NO_ABSENCE_CHIP, title="; ".join(absence)) if absence else "",
        _chip(IMPORT_CHIP) if review else "",
    )
    return rows, hashes, chips


def _audit_card(conn: sqlite3.Connection, audited: str) -> str:
    """The last finished audit, beside the steps: its date and one mark per claim, by verdict,
    as a link to Claims. A Supported mark is green only where its verdict earned it (_vcls), so
    support that rests on the AI reviewer, or is not current, stays ink here too."""
    states = queue(conn)
    by: dict[str, list[ClaimState]] = {g: [] for g, _ in GROUPS}
    for st in states:
        by[_verdict_group(st)].append(st)
    if not states:
        return ""
    marks, said = [], []
    for g, name in GROUPS:
        if g == "you" or not by[g]:
            continue
        said.append(f"{len(by[g])} {name}")
        for i, st in enumerate(by[g]):
            cls = _vcls(st) if g == "sup" else ("v-nt" if g == "not" or st.untested else "")
            marks.append(f"<i class='s {g}{' first' if i == 0 else ''} {cls}'></i>")
    legend = "".join(
        f"<li class='{g}'><span class='n'>{len(by[g])}</span>{icon(_group_icon(g, by[g]))}"
        f"<span>{e(name)}</span></li>"
        for g, name in GROUPS
        if g != "you" and by[g]
    )
    return (
        f"<a class='sidecard audit' href='/claims' aria-label='Audited {e(audited)}: "
        f"{e(', '.join(said))}. Open Claims'><span class='hd'><span class='lbl'>Audited</span>"
        f"<span>{e(audited)}</span></span><span class='tally' aria-hidden='true'>"
        f"{''.join(marks)}</span><ul class='legend'>{legend}</ul></a>"
    )


def setup_page(
    conn: sqlite3.Connection,
    page: Page,
    *,
    inputs_folder: str,
    order: list[str],
    ready: list,  # core.casework.cases.Ready
    counts: dict[str, int],
    model_lines: list[tuple[str, str]] | None,
    model_note: str,
    estimate: str,
    job_kind: str | None,
    resumable: str | None,
    protection: str = "plain",  # core.casework.protect.state
    recovery_key: str | None = None,
    recovery_unconfirmed: bool = False,
    cloud: object | None = None,  # core.casework.cloud.CloudChoice
    cloud_case: dict | None = None,  # the case's saved cloud settings
    cloud_key: str | None = "",  # None: a key is set up; else why not
    cloud_key_from: str | None = None,  # core.llm.cloud.key_source
    model_ok: bool | None = None,  # the last model check passed, failed, or none ran
    audited: str | None = None,  # the date of the last finished audit, if one finished
    backup_root: str | None = None,  # where a backup goes by default; None: no backup here
    open_claims: bool = False,  # the request asked for the folded claims table open
    open_step: str = "",  # the request asked for this step's (or fold's) row open
) -> str:
    """Set up and run as a rail of five steps. A done step is one row (its name, its key fact
    and the limits it keeps in view) that opens in place; the step that needs the examiner is
    the one raised card, open; a step still to do after it is a quiet row. Beside the rail, the
    case's facts and the last audit; under it, the case file's housekeeping (name, encryption,
    backup)."""
    busy = job_kind is not None
    audit_busy = job_kind == "audit"
    saved = cloud_case or {}
    local = not saved.get("allowed")
    # No refresh while the recovery key is on screen: it must not vanish mid-copy.
    refresh = 10 if busy and recovery_key is None else None
    state = _step_states(ready, model_ok, local)
    where = [r for r in ready if getattr(r, "step", "") == "model"]
    unready = [r for r in where if not r.ok]
    blocking = [r for r in ready if not r.ok and r.blocks and r.acknowledge is None]

    # which step needs the examiner: the first still to do. Claims are proposed on the case's
    # model, so with no claim yet and no choice of where the AI runs, that choice comes first.
    todo = [name for name, _ in STEPS[:4] if state[name] is False]
    now = todo[0] if todo else None
    if now == "claims" and not order and unready and state["model"] is False:
        now = "model"
    run_waits = audited is None or bool(resumable)
    if now is None and (run_waits or audit_busy) and not blocking:
        now = "run"

    def kind(name: str) -> str:
        if name == now:
            return "now"
        return {True: "done", False: "todo"}.get(state[name], "idle")  # type: ignore[arg-type]

    def shown(name: str) -> bool:
        """The step's row is drawn open: it was asked for, or the page reloads itself (a reload
        would snap shut a row opened by hand)."""
        return bool(refresh) or open_step == name or (name == "claims" and open_claims)

    def back(name: str) -> str:
        """Where a form in the step comes back to. The screen runs no scripts and the server
        never sees a fragment, so a form in a row that opens in place says which row to draw
        open again."""
        return "/setup" if name == now else f"/setup?open={name}"

    steps: list[str] = []

    # 1. files
    srcs = sources(conn)
    govdocs = {r[0]: r for r in conn.execute("SELECT source_id, title, doc_kind FROM govdocs")}
    rows, hashes, file_chips = _file_rows(conn, srcs, govdocs, counts)
    n_gov = sum(1 for s in srcs if s[0] in govdocs)
    n_rep = len(srcs) - n_gov
    if state["files"]:
        files_fact = e(f"{_n(n_rep, 'phone report')}, {_n(n_gov, 'government document')}")
    else:
        files_fact = e(
            " ".join(r.text for r in ready if getattr(r, "step", "") == "files" and not r.ok)
        )
    out = [
        f"<ul class='files'>{''.join(rows)}</ul>" if rows else "<p class='muted'>No files yet.</p>"
    ]
    out.append(
        "<details class='fold'><summary>Hashes and where the copies are kept</summary>"
        "<p class='muted'>Read-only copies in "
        f"<span class='mono'>{e(inputs_folder)}</span>. Your original files are not changed."
        "</p>"
        + (
            "<table class='tidy hashes'><thead><tr><th>File</th><th>SHA-256</th></tr></thead>"
            + "".join(hashes)
            + "</table>"
            if hashes
            else ""
        )
        + "</details>"
    )
    has_run = conn.execute("SELECT 1 FROM pipeline_runs LIMIT 1").fetchone() is not None
    if srcs and not has_run:
        options = "".join(
            f"<option value='{e(s[0])}'>{value(s[4])}</option>" for s in srcs
        )  # s = (id, kind, fidelity, extraction, file name, ...)
        out.append(
            "<details class='fold' id='remove-file'><summary>Remove a wrongly imported file"
            "</summary><p class='muted'>Only before the first audit. Mabillon's copy and its "
            "records go; your original file is not touched, and the audit log keeps the "
            "removal with the file's SHA-256.</p>"
            + page.form(
                "/case/remove_file",
                f"<label>File {_select('source', options)}</label> "
                "<input type='text' name='reason' required maxlength='500' size='40' "
                "placeholder='Why, in one sentence' aria-label='Why the file is removed'> "
                f"<button type='submit'{' disabled' if busy else ''}>Remove the file</button>",
                back=back("files"),
                anchor="files",
            )
            + "</details>"
        )
    out.append(
        f"<details class='add-files'{'' if n_rep else ' open'}><summary>Add a file"
        "</summary><div class='uploads'>"
        + _upload_form(page, "govdoc", "Government document (PDF)", ".pdf", busy)
        + _upload_form(
            page,
            "report",
            "Phone report",
            ".xlsx,.pdf,.ufdr,.zip,.xml",
            busy,
            hint="Cellebrite or Magnet AXIOM. Tested: UFDR report version 7.48 only.",
        )
        + "</div></details>"
    )
    steps.append(
        _step("files", "Files", kind("files"), files_fact, "".join(out), file_chips, shown("files"))
    )

    # 2. claims
    out = []
    claims = {c.id: c for c in pipeline.load_claims(conn, include_removed=True)}
    has_paras = conn.execute("SELECT 1 FROM govdoc_paragraphs LIMIT 1").fetchone() is not None
    if not has_paras:
        out.append("<p class='muted'>Import the government document first.</p>")
    else:
        # Claims are proposed on the case's model, so the button names it, and waits (with a
        # link to step 4) until where the AI runs is chosen and can run: the app refuses then.
        on = (
            ""
            if unready or saved.get("chosen") is not True
            else " with Opus"
            if saved.get("allowed") is True
            else " with the local model"
        )
        if not where:  # no choice to make on this screen: the local model, as before
            on = " with the local model"
        wait = (
            f"<p class='muted'>First, step 4: <a href='#model'>{e(unready[0].text)}</a></p>"
            if unready
            else ""
        )
        # the step's one main action, while the case has no claim and the step needs you
        lead = " class='primary'" if now == "claims" and not order else ""
        out.append(
            page.form(
                "/claims/propose",
                f"<div class='inline-actions'><button type='submit'{lead}"
                + (" disabled" if busy or unready else "")
                + f">Propose claims{on}</button>"
                "<a class='button' href='/claim/new'>Add a claim yourself</a></div>"
                + wait
                + "<p class='muted'>Nothing is audited until you accept it.</p>",
                "plain",
                back="/setup",
                anchor="claims",
            )
        )
    removed = [c for c in claims.values() if c.status.value == "removed"]
    waiting = [cid for cid in order if claims[cid].status.value == "proposed"]
    if order or removed:
        # After an audit with nothing left to decide, the table is reference: it folds. The
        # screen runs no scripts and the server never sees a fragment, so a form in the table
        # comes back with ?claims=1 and the table (and its step's row) is drawn open again.
        # That holds while a claim still waits too: deciding the last one folds the table, and
        # the row must stay in view. While any job runs the page reloads itself, which would
        # close a fold opened by hand, so the table stays in view then.
        folded = audited is not None and not waiting and not busy
        cback = "/setup?claims=1" if audited is not None and not audit_busy else back("claims")
        if folded:
            n_c, n_r = len(order), len(removed)
            said = f"{n_c} claim{'' if n_c == 1 else 's'}" + (f" and {n_r} removed" if n_r else "")
            out.append(
                f"<details class='fold' id='claims-table'{' open' if open_claims else ''}>"
                f"<summary>{said}: reword, reorder or remove one</summary>"
            )
        out.append(
            "<table class='tidy claim-order'><thead><tr><th>#</th><th>Claim</th>"
            "<th>Status</th><th>Text</th><th>Decide</th></tr></thead>"
        )
        for n, cid in enumerate(order, 1):
            c = claims[cid]
            place = _where_short(conn, c.paragraph_id)
            out.append(
                f"<tr id='claim-{e(cid)}'><td class='brief'>{n}</td><td class='brief'>"
                f"<a href='{e(link('/claim', id=cid))}'>"
                f"{e(claim_name(conn, cid, c.paragraph_id))}</a>"
                f"<span class='where'>{e(place)}</span>"
                f"<span class='kind'>{e(c.claim_type.value.replace('_', ' '))}</span></td>"
                f"<td class='brief'>{e(c.status.value)}"
                f"{' (added by the expert)' if c.model_run_id is None else ' (model)'}</td>"
                f"<td>{q(c.text)}{_not_in_paragraph(conn, c)}{_claim_paragraph(conn, c)}</td>"
                f"<td class='decide'>"
                f"{_claim_buttons(page, cid, c.status.value, c.text, audit_busy, cback)}"
                "</td></tr>"
            )
        out.append("</table>")
        if waiting and not audit_busy:
            alone = [
                c
                for c in map(claims.__getitem__, waiting)
                if waits_alone(conn, c.paragraph_id, c.text, c.claim_type)
            ]
            n_held = sum(claim_guard.names_no_record(c.text, c.claim_type) for c in alone)
            n_w = len(waiting) - len(alone)
            one = n_held == 1
            held_note = (
                f" {n_held} name{'s' if one else ''} no record of {'its' if one else 'their'} own"
                f" and wait{'s' if one else ''} for you one by one, with"
                f" {'its' if one else 'their'} paragraph open."
                if n_held
                else ""
            )
            # a claim can wait for both reasons; it is counted once, under the first
            if n_named := len(alone) - n_held:
                one = n_named == 1
                held_note += (
                    f" {n_named} write{'s' if one else ''} a name or number"
                    f" {'its' if one else 'their'} paragraph does not and"
                    f" wait{'s' if one else ''} for you one by one."
                )
            out.append(
                page.form(
                    "/claims/accept_all",
                    f"<input type='hidden' name='claims' value='{e(','.join(waiting))}'>"
                    "<div class='inline-actions'>"
                    + (
                        "<button type='submit'>Accept all "
                        f"{n_w} proposed claim{'s' if n_w != 1 else ''} as written</button>"
                        if n_w
                        else ""
                    )
                    + "<span class='muted'>"
                    + ("Read them first. Each acceptance is logged under your name." if n_w else "")
                    + f"{held_note if n_w else held_note.lstrip()}</span></div>",
                    "plain",
                    back=cback,
                    anchor="claims",
                )
            )
        if removed:
            out.append(
                "<div class='removed'><p class='muted'>Removed, not audited.</p><ul>"
                + "".join(
                    f"<li><a href='{e(link('/claim', id=c.id))}'>"
                    f"{e(claim_name(conn, c.id, c.paragraph_id))}</a>"
                    + (
                        ""
                        if audit_busy
                        else page.form(
                            "/claim/edit",
                            f"<input type='hidden' name='claim' value='{e(c.id)}'>"
                            "<button type='submit' name='status' value='accepted'>Put back"
                            "</button>",
                            "inline",
                            cback,
                            "claims",
                        )
                    )
                    + "</li>"
                    for c in removed
                )
                + "</ul></div>"
            )
        if folded:
            out.append("</details>")
    if has_paras and job_kind != "propose":  # half a proposal would list what is not read yet
        out.append(_left_out_box(conn, left_out(conn)))
    if has_paras:
        out.append(_events_box(conn, page, audit_busy, back("claims")))
    if state["claims"]:
        claims_fact = e(f"{_n(len(order), 'claim')} to audit")
    else:
        claims_fact = e(
            " ".join(r.text for r in ready if getattr(r, "step", "") == "claims" and not r.ok)
        )
    steps.append(
        _step("claims", "Claims", kind("claims"), claims_fact, "".join(out), "", shown("claims"))
    )

    # 3. owners, then the other people the document names
    people = [
        name
        for (name,) in conn.execute(
            "SELECT p.name FROM stipulations s JOIN persons p ON p.id = s.person_id"
            " WHERE s.kind = 'device_owner' AND s.status = 'confirmed' ORDER BY s.subject_id"
        )
    ]
    if state["owners"]:
        owners_fact = q(", ".join(dict.fromkeys(people)))
    elif state["owners"] is False:
        owners_fact = e(
            " ".join(r.text for r in ready if getattr(r, "step", "") == "owners" and not r.ok)
        )
    else:
        owners_fact = "No devices imported."
    steps.append(
        _step(
            "owners",
            "Who used each phone",
            kind("owners"),
            owners_fact,
            _devices(conn, page, back("owners"), heading=False) + _identities_step(conn),
            _chip(STIPULATED_CHIP) if people else "",
            shown("owners"),
        )
    )

    # 4. where the AI runs (chosen first: claims are proposed on it), then the local model
    out = []
    check_form = page.form(
        "/model/check",
        "<div class='inline-actions'><button type='submit'"
        + (" disabled" if busy else "")
        + ">Check the model now</button></div>",
        "plain",
        back=back("model"),
        anchor="model",
    )
    lines = (
        "<ul>"
        + "".join(
            f"<li>{'' if lvl == 'ok' else '<strong>'}{e(msg)}"
            f"{'' if lvl == 'ok' else '</strong>'}</li>"
            for lvl, msg in model_lines
        )
        + "</ul>"
        if model_lines
        else ""
    )
    model_fold = True
    unchecked = model_note.startswith(NOT_CHECKED + " ")
    if model_ok is False:
        local_said = "Local model failed its check"
    elif model_ok:
        local_said = "Local model passed its check"
    elif unchecked:
        local_said = "Local model not checked yet"
    else:
        local_said = "The local model"
    if cloud is not None:
        # The check of the local model sits under the choice that needs it. With Fast chosen
        # the local model is not used, and the line says so. It says chosen, not runs: Fast may
        # be chosen and unable to run (no key). Open while a check runs or has a result to
        # read: the page reloads itself during a check, and a reload would close a fold the
        # expert opened; a failed check's lines are never left folded.
        opened = " open" if model_lines or job_kind == "model_check" or model_ok is False else ""
        local_fold = (
            f"<details class='fold' id='local-model'{opened}><summary>"
            + (
                f"{icon('computer')}{e(local_said)}"
                if local
                else "The local model: not used while Fast is chosen for this case"
            )
            + "</summary>"
            + (
                "<p class='muted'>Needed only for a case that runs on this computer.</p>"
                if local
                else ""
            )
            + lines
            + f"<p class='muted'>{e(model_note)}</p>"
            + check_form
            + "</details>"
        )
        out.append(
            cloud_section(
                page,
                cloud,
                saved,
                cloud_key,
                job_kind in ("audit", "propose"),
                key_from=cloud_key_from,
                encrypted=protection != "plain",
                local_model=local_fold,
                back=back("model"),
                lead=now == "model",
            )
        )
        model_title = "Where this case's AI runs" if now == "model" else "The model"
        # The choice never shuts: the consent box and the box about sexual material involving
        # a minor stay in view in every state, also once the choice is saved. Outside its turn
        # the step is a quiet open card, not a row, and the card's own first line says where
        # the AI runs, so the step's head carries no fact of its own.
        model_fold = False
        model_fact = ""
        model_chip = ""
        if saved.get("chosen") is not True:
            model_chip = "Not chosen yet"
        elif unready:
            model_chip = "Cannot run yet"
        elif model_ok is False and local:
            model_chip = "The model failed its check"
    else:  # no choice to make on this screen: the local model, as before
        out.append(lines)
        if unchecked:
            # "Not checked yet." shows; how the check runs and how long the first takes fold.
            out.append(
                read_more(e(NOT_CHECKED), f"<p>{e(model_note)}</p>", "about the model check")
            )
        else:
            out.append(f"<p class='muted'>{e(model_note)}</p>")
        out.append(check_form)
        model_title = "The model"
        model_fact = e(local_said)
        model_chip = "The model failed its check" if model_ok is False else ""
    steps.append(
        _step(
            "model",
            model_title,
            kind("model"),
            model_fact,
            "".join(out),
            f"<span class='chip todo'>{e(model_chip)}</span>" if model_chip else "",
            shown("model"),
            model_fold,
        )
    )

    # 5. run
    out = []
    # A line still to do links to its step above, so the list is also the way there. The done
    # lines are the rows of the rail, each with its fact.
    anchors = {"files": "files", "claims": "claims", "owners": "owners", "model": "model"}

    def todo_line(text: str, step: str) -> str:
        anchor = anchors.get(step)
        return f"<a href='#{anchor}'>{text}</a>" if anchor else text

    waits = [
        "<li class='todo'><strong>To do</strong>: "
        f"{todo_line(e(r.text), getattr(r, 'step', ''))}</li>"
        for r in ready
        if not r.ok
    ]
    if model_ok is False and local:
        waits.append(
            "<li class='todo'><strong>To do</strong>: the model failed its check. "
            "<a href='#model'>See step 4.</a></li>"
        )
    if waits:
        out.append(f"<ul class='ready'>{''.join(waits)}</ul>")
    if resumable:
        out.append(f"<p><strong>{e(resumable)}</strong></p>")
    # "Rough estimate for 23 claims: about 6 h 52 min." shows; how it was worked out (calls per
    # claim, seconds per call, the computer it was measured on) folds. A case audited before
    # has a second note to fold, and the two share one Read more (below), not one each.
    head, how = estimate.partition(" (")[::2]
    # a time measured on another computer says so in view, not only in the fold
    head += ", not measured on this computer." if "not this computer" in how else "."
    again_too = bool(audited) and not resumable and not audit_busy
    if how and again_too:
        out.append(f"<p class='short'>{e(head)}</p>")
    elif how:
        out.append(read_more(e(head), f"<p>{e(estimate)}</p>", "about the estimate"))
    else:
        out.append(f"<p>{e(estimate)}</p>")
    acks = "".join(
        f"<p><label><input type='checkbox' name='{e(r.acknowledge)}' value='1'> Run without it: "
        "I accept that checks on who sent a message may come back inconclusive.</label></p>"
        for r in ready
        if not r.ok and r.acknowledge
    )
    if audit_busy:
        out.append("<p><a href='/run'>The audit is running. See its progress.</a></p>")
    else:
        start = "Resume the audit" if resumable else "Start the audit"
        again = ""
        if audited and not resumable:
            start = "Run the full audit again"
            again = read_more(
                f"This case was audited on {e(audited)}. To apply decisions you made since, use "
                "Re-run verdicts instead.",
                (f"<p>{e(estimate)}</p>" if how else "")
                + f"<p>This case was audited on {e(audited)}. Running it again "
                "sends every claim through the model again, for hours; your evidence decisions "
                "are kept. To apply decisions you made since, use Re-run verdicts in the "
                "Verdicts are out of date banner instead (rules only, no model).</p>",
                "about running the audit again",
            )
        off = " disabled" if (busy or blocking) else ""
        # the page's main action while the audit is what waits; running a finished audit
        # again is not, so that button is a plain one
        lead = " class='primary'" if run_waits else ""
        out.append(
            page.form(
                "/audit/start",
                acks + again + "<details class='options'><summary>More options</summary>"
                "<div class='checks'><label><input type='checkbox' name='ai_review' value='1'> "
                "Also run the AI reviewer. It sorts evidence and decides nothing.</label>"
                "<label><input type='checkbox' name='label_all' value='1'> Also label claims a "
                "failed check already decides. Their verdict cannot change.</label><label><input "
                "type='checkbox' name='no_challenge' value='1'> Skip the challenge step, code's "
                "search for what undercuts a claim close to supported.</label></div></details>"
                "<div class='inline-actions'>"
                f"<button type='submit'{lead}{off}>"
                f"{icon('lock') if blocking else ''}{start}</button>"
                "</div>",
                back="/run",
            )
        )
    run_done = bool(audited) and not resumable and not audit_busy
    if now == "run":
        node = "<span class='node cur' role='img' aria-label='To do'></span>"
    elif run_done and not todo:
        node = f"<span class='node ok' role='img' aria-label='Done'>{icon('check')}</span>"
    else:
        node = (
            "<span class='node wait' role='img' aria-label='Not yet'>"
            f"{icon('lock') if blocking else ''}</span>"
        )
    steps.append(
        f"<li class='step {'now' if now == 'run' else 'later'}'><div class='panel'>"
        f"<div class='phead'>{node}<h2 id='run'>Run the audit</h2></div>{''.join(out)}</div></li>"
    )

    # the headline: what the page waits for
    needs = len(todo) + (1 if run_waits and not audit_busy else 0)
    if busy:
        headline = {
            "audit": "The audit is running",
            "propose": "Proposing claims",
            "model_check": "Checking the model",
        }.get(job_kind or "", "Working in the background")
    elif not srcs:
        headline = "Start with the files"
    elif needs:
        headline = f"{needs} step{'s' if needs > 1 else ''} need{'' if needs > 1 else 's'} you"
    else:
        headline = "Every step is done"
    done = sum(
        1
        for name, _ in STEPS
        if name != now and (state.get(name) or (name == "run" and run_done and not todo))
    )
    hero = f"<header class='hero'><h1>{e(headline)}</h1></header>"

    # the case file: housekeeping that is not a step
    name_row = name_form(page, "/setup")
    casefile = (
        (f"<div class='cfrow' id='name'>{icon('user')}{name_row}</div>" if name_row else "")
        + encryption_section(page, protection, busy, recovery_key is not None, shown("encryption"))
        + (
            backup_section(page, busy, backup_root, protection, shown("backup"))
            if backup_root is not None
            else ""
        )
    )
    locked = {"plain": "Not encrypted", "partial": "Not finished"}.get(protection, "Encrypted")
    side = (
        "<aside class='side' aria-label='This case'><div class='sidecard'><h2>This case</h2>"
        "<dl class='kv'>"
        f"<div><dt>Files</dt><dd>{len(srcs)}</dd></div>"
        f"<div><dt>Hashes</dt><dd>{'SHA-256' if srcs else 'None yet'}</dd></div>"
        f"<div><dt>Claims</dt><dd>{len(order)}</dd></div>"
        f"<div><dt>Encryption</dt><dd>{locked}</dd></div></dl></div>"
        + (_audit_card(conn, audited) if audited else "")
        + "</aside>"
    )
    body = (
        "<div class='pg-setup'>"
        + hero
        + recovery_box(page, recovery_key, recovery_unconfirmed)
        + "<div class='cols'><div class='rail'>"
        f"<ol class='steps' aria-label='Steps: {done} of {len(STEPS)} done'>"
        f"{''.join(steps)}</ol>"
        f"<h2 class='cf-head'>Case file</h2><div class='casefile'>{casefile}</div></div>"
        f"{side}</div></div>"
    )
    if refresh:
        # A page that reloads itself every few seconds would snap an opened fold shut each
        # time, so while a job runs the folds are drawn open: the long text shows, as before.
        body = _FOLD.sub(_drawn_open, body)
    return page.wrap("Set up and run", body, refresh=refresh)


# What shows of the Fast explanation before "Read more": its first sentence, word for word from
# core.casework.cloud.FAST_EXPLAINED (a test holds it to that), so the short line cannot drift
# from the signed text. Only the sentence that says something is sent: "never leave this
# computer" without the list of what is sent beside it would read as if nothing from the phones
# goes out, so that sentence stays with the list, in the fold. The consent box under it, always
# in view, says that excerpts of the evidence are sent.
FAST_SHORT = ("With Fast, Mabillon sends one question at a time to Anthropic.",)


def _cloud_now(choice: object, saved: dict) -> str:
    """Where the case's AI runs now, in one line: not chosen, Fast, Fast that cannot run yet, or
    this computer, each with the choice's own reason."""
    from core.casework.cloud import FAST, LOCAL

    why = str(getattr(choice, "why", ""))
    if saved.get("chosen") is not True:
        return "Choose before proposing claims or running the audit."
    if getattr(choice, "use", False):
        return f"{FAST}. {why}"
    if saved.get("allowed") is True:
        return f"{FAST} is chosen, but it cannot run yet. {why.removeprefix('Local model: ')}"
    return f"{LOCAL}. {why.removeprefix('Local model: ')}"


def cloud_section(
    page: Page,
    choice: object,
    saved: dict,
    key_problem: str | None,
    busy: bool,
    key_from: str | None = None,
    encrypted: bool = False,
    local_model: str = "",
    back: str = "/setup",
    lead: bool = False,
) -> str:
    """The model step's choice of where the case's AI runs: Fast (Opus through Anthropic,
    recommended) or on this computer, as two cards, each with what it needs under it (the key;
    the local model's check, `local_model`). Nothing is pre-chosen and the attestation is never
    pre-ticked: it is the expert's own statement, made each time Fast is chosen. The two consent
    boxes sit under the cards, whole and never folded. The cards hold forms of their own (the
    key, the model check), and a form cannot sit inside a form, so the choice's fields name
    their form (the form attribute) and the form itself is the row with the Save button.
    `lead`: this step is the one that needs the examiner, so Save is the page's main action."""
    from core.casework.cloud import ATTESTATION, CSAM_NOTE, FAST, FAST_EXPLAINED, LOCAL
    from core.llm.cloud import NO_KEY, key_env_in_use, key_from_environment

    off = " disabled" if busy else ""
    chosen = saved.get("chosen") is True
    allowed = saved.get("allowed") is True
    csam = saved.get("csam") is True
    fast_pick = " checked" if chosen and allowed else ""
    local_pick = " checked" if chosen and not allowed else ""
    of = " form='cloud-choice'"
    main = " class='primary'" if lead else ""

    # the key, under the choice that needs it
    if key_problem is None and key_from_environment():
        key = (
            "<p class='keynote'>The Anthropic key in use comes from "
            f"<span class='mono'>{e(key_env_in_use())}</span>. "
            "Change or unset it there; a key saved here would not be used.</p>"
        )
    else:
        # The key form folds away until the case opts in: a local-only case does not need it.
        key = f"<details class='fold keyfold'{' open' if allowed else ''}><summary>{icon('key')}"
        if key_problem is None and key_from == "case":
            key += (
                "An Anthropic key is saved in this case, encrypted with the case's key.</summary>"
            )
        elif key_problem is None:
            key += (
                "An Anthropic key is saved on this computer, not encrypted.</summary><p "
                "class='muted'>Every case without a key of its own uses it."
                + (
                    " To seal a key in this case instead, save it below for this case only."
                    if encrypted
                    else ""
                )
                + "</p>"
            )
        elif key_problem.startswith(NO_KEY):
            key += (
                "No cloud key yet</summary><p class='muted'>Paste the key Mabillon gave you "
                "below.</p>"
            )
        else:
            key += f"No usable cloud key</summary><p class='muted'>{e(key_problem)}.</p>"
        key += page.form(
            "/cloud/key",
            (
                "<fieldset class='checks'><legend>Use it for</legend>"
                "<label><input type='radio' name='scope' value='computer'"
                f"{'' if key_from == 'case' else ' checked'}> Every case on this computer</label>"
                "<label><input type='radio' name='scope' value='case'"
                f"{' checked' if key_from == 'case' else ''}> Only this case, encrypted with the "
                "case's key</label></fieldset>"
                if encrypted
                else ""
            )
            + "<div class='inline-actions'><input type='password' name='api_key' required "
            "autocomplete='off' placeholder='sk-ant-...' aria-label='Cloud key'>"
            f"<button type='submit'{off}>Save the key</button></div>"
            "<p class='muted'>The key Mabillon gave you, or your firm's own key if its "
            "Anthropic account has zero data retention in writing. For every case it is saved "
            "on this computer, readable by your user account; for one encrypted case, inside "
            "that case, encrypted. It is never shown again.</p>",
            back=back,
            anchor="cloud",
        )
        if key_problem is None and key_from in ("case", "file"):
            key += page.form(
                "/cloud/key/remove",
                f"<button type='submit'{off}>Remove the saved key</button>",
                "inline",
                back=back,
                anchor="cloud",
            )
        key += "</details>"

    return (
        "<div id='cloud'>"
        # the card's own headline asks the question when this step is the one that needs you
        + ("" if lead else "<h3>Where this case's AI runs</h3>")
        + f"<p class='now'><strong>{e(_cloud_now(choice, saved))}</strong></p>"
        "<fieldset class='opts'><legend class='vh'>Choose one</legend>"
        "<div class='opt'><label><input type='radio' name='mode' value='fast' required"
        f"{fast_pick}{of}><span class='name'>{e(FAST)}</span>"
        "<span class='desc'>Every model step runs on Opus.</span></label>"
        f"<div class='foot'><span class='chip plain'>recommended</span>{key}</div></div>"
        "<div class='opt'><label><input type='radio' name='mode' value='local' required"
        f"{local_pick}{of}><span class='name'>{e(LOCAL)}</span>"
        "<span class='desc'>Every model step runs on the local model; slower.</span></label>"
        f"<div class='foot'>{local_model}</div></div></fieldset>"
        # The whole signed explanation stays on the page, in the fold. The line above it is
        # its own first sentence, word for word, so nothing new is said about privacy.
        + read_more(
            e(" ".join(FAST_SHORT)),
            f"<p>{e(FAST_EXPLAINED)}</p>",
            "what Fast sends and what is kept",
        )
        + "<div class='consent'>"
        f"<label class='tick'><input type='checkbox' name='allowed' value='1'{of}>"
        f"<span>For Fast: {e(ATTESTATION)}</span></label>"
        "<label class='tick'><input type='checkbox' name='csam' value='1'"
        f"{' checked' if csam else ''}{of}><span>{e(CSAM_NOTE)} This case then runs only on this "
        "computer. If unsure, tick it.</span></label></div>"
        + page.form(
            "/cloud/case",
            f"<div class='pfoot'><button type='submit'{main}{off}>Save the choice</button></div>",
            "choice",
            back=back,
            anchor="cloud",
        ).replace("<form ", "<form id='cloud-choice' ", 1)
        + "</div>"
    )


def recovery_box(page: Page, key: str | None, unconfirmed: bool = False) -> str:
    if key is None:
        if not unconfirmed:
            return ""
        return (
            "<div class='flash err recovery' id='recovery' role='alert'><p><strong>This case "
            "may have no usable recovery key.</strong> One was made, but Mabillon stopped or the "
            "case was locked before anyone said it was written down. If you did not write it "
            "down, make a new one now: without it, a lost passphrase loses the case. "
            "<a href='/setup?open=encryption#encryption'>Make a new recovery key</a></p></div>"
        )
    return (
        "<div class='flash recovery' id='recovery' role='alert'><h2>Recovery key</h2>"
        "<p><strong>Write down this case's recovery key now.</strong> It opens the case if the "
        "passphrase is lost. Mabillon keeps no copy anywhere: once you press the button below, "
        "it cannot be shown again. Keep it away from this computer (on paper, or in your "
        "password manager). Until then, this case cannot be locked.</p>"
        f"<p class='mono recovery-key'>{e(key)}</p>"
        + page.form(
            "/case/recovery/done",
            "<button type='submit'>I have written it down</button>",
            "inline",
            back="/setup",
        )
        + "</div>"
    )


def _cfold(name: str, mark: str, title: str, said: str, body: str, is_open: bool) -> str:
    """One row of the case file that opens in place: its name and, in view while it is closed,
    the one line that must not be missed (`said`, HTML)."""
    return (
        f"<details class='cfold'{' open' if is_open else ''}><summary>{icon(mark)}"
        f"<h2 id='{e(name)}'>{e(title)}</h2><span class='said'>{said}</span>"
        f"<span class='chev'>{icon('down')}</span></summary><div class='body'>{body}</div>"
        "</details>"
    )


def backup_section(
    page: Page, busy: bool, root: str, protection: str, is_open: bool = False
) -> str:
    """Back up this case (core/casework/backup.py): a verified copy of the whole folder."""
    off = " disabled" if busy else ""
    wait = "<p class='muted'>Wait until the background work finishes.</p>" if busy else ""
    kept = {
        "plain": "This case is not encrypted, so neither is its backup.",
        # a key file exists but the database or a copied input is still plain (protect.state)
        "partial": "Encryption of this case did not finish, so part of its backup is not "
        "encrypted either.",
    }.get(
        protection, "The backup stays encrypted and opens with the same passphrase or recovery key."
    )
    # The row's line keeps the warning that a backup is not (or not all) encrypted in view;
    # what is copied, where to keep it and how to restore open with the row.
    short = "A verified copy of this case in a new folder." + (
        f" {kept}" if protection in ("plain", "partial") else ""
    )
    return _cfold(
        "backup",
        "book",
        "Back up this case",
        e(short),
        "<p>Makes a new folder with a verified copy of this case: its database, audit log, "
        f"settings and file copies. {e(kept)} Copy that folder to a drive kept off this "
        "computer. To restore, copy the backup folder whole into the cases folder; it opens "
        "as a case.</p>"
        + wait
        + page.form(
            "/case/backup",
            "<label>Folder to make the backup in <input type='text' name='to' size='40' "
            f"placeholder='{e(root)}' aria-label='Folder to make the backup in'></label> "
            f"<button type='submit'{off}>Back up this case</button>",
            back="/setup?open=backup",
            anchor="backup",
        ),
        is_open,
    )


def encryption_section(
    page: Page, protection: str, busy: bool, key_shown: bool = False, is_open: bool = False
) -> str:
    off = " disabled" if busy else ""
    wait = "<p class='muted'>Wait until the background work finishes.</p>" if busy else ""
    back = "/setup?open=encryption"
    if protection == "plain":
        # the lost-passphrase warning is in view on the closed row, and again by the button
        return _cfold(
            "encryption",
            "unlock",
            "Encrypt this case",
            f"This case is <strong>not encrypted</strong>. {e(PASSPHRASE_HINT.split('. ', 1)[1])}",
            "<p class='muted'>Locks the database and the file copies with a passphrase "
            "(AES-256). One way; it can take a few minutes, so keep this page open.</p>"
            + wait
            + page.form(
                "/case/encrypt",
                "<input type='password' name='passphrase' required minlength='12' "
                "autocomplete='new-password' placeholder='Passphrase' aria-label='Passphrase'> "
                "<input type='password' name='passphrase2' required autocomplete='new-password' "
                "placeholder='The passphrase again' aria-label='The passphrase again'>"
                f"<p class='muted'>{e(PASSPHRASE_HINT)}</p>"
                f"<button type='submit'{off}>Encrypt this case</button>",
                back=back,
                anchor="encryption",
            ),
            is_open,
        )
    if protection == "partial":
        # a warning at the moment of acting: whole and in view, never a row that opens
        return (
            f"<div class='cfrow open'>{icon('unlock')}<h2 id='encryption'>Encryption</h2>"
            "<div class='body'>"
            "<p><strong>Encryption did not finish.</strong> Part of this case is still not "
            "encrypted. Enter the passphrase chosen when it started (or the recovery key) to "
            "finish; nothing is lost either way.</p>"
            + wait
            + page.form(
                "/case/encrypt",
                "<input type='password' name='passphrase' required size='30' "
                "autocomplete='current-password' placeholder='Passphrase or recovery key' "
                "aria-label='Passphrase or recovery key'> "
                f"<button type='submit'{off}>Finish encrypting</button>",
                back="/setup",
                anchor="encryption",
            )
            + "</div></div>"
        )
    return (
        f"<div class='cfrow'>{icon('lock')}<h2 id='encryption'>Encryption</h2>"
        "<span class='said'>This case is <strong>encrypted</strong>. It stays unlocked until you "
        "lock it or stop Mabillon.</span>"
        + (
            "<p class='muted'>Write down the recovery key at the top of this page before you "
            "lock the case.</p>"
            if key_shown
            else page.form(
                "/case/lock",
                f"<button type='submit'{off}>Lock this case now</button>",
                back="/cases",
            )
        )
        + "</div>"
        + _cfold(
            "passphrase",
            "key",
            "Passphrase and recovery key",
            "Change the passphrase, or make a new recovery key.",
            wait
            + "<h3>Change the passphrase</h3>"
            + page.form(
                "/case/passphrase",
                "<input type='password' name='current' required size='34' "
                "autocomplete='current-password' "
                "placeholder='Current passphrase or recovery key' "
                "aria-label='Current passphrase or recovery key'><br>"
                "<input type='password' name='new' required minlength='12' "
                "autocomplete='new-password' placeholder='New passphrase' "
                "aria-label='New passphrase'> "
                "<input type='password' name='new2' required autocomplete='new-password' "
                "placeholder='The new passphrase again' aria-label='The new passphrase again'><br>"
                "<button type='submit'>Change the passphrase</button> <span class='muted'>The "
                "recovery key stays the same.</span>",
                back=back,
                anchor="encryption",
            )
            + "<h3>Make a new recovery key</h3>"
            + page.form(
                "/case/recovery/new",
                "<p class='muted'>For a lost or never written down recovery key. The new key is "
                "shown once at the top of this page; the old one stops opening the case.</p>"
                "<input type='password' name='passphrase' required size='34' "
                "autocomplete='current-password' placeholder='Passphrase' aria-label='Passphrase'> "
                f"<button type='submit'{off}>Make a new recovery key</button>",
                back="/setup",
                anchor="recovery",
            ),
            is_open,
        )
    )


def _events_box(conn: sqlite3.Connection, page: Page, locked: bool, back: str = "/setup") -> str:
    """The events the document defines and claims are dated by ("the SEARCH"), as the expert
    entered them, with a form to add one (core/review/actions.add_event)."""
    from core.audit import case_events

    events = case_events.stored(conn)
    out = [
        # folded, as the page's other optional steps are: most cases need no events
        "<details class='fold' id='events'><summary>Events the document defines"
        f"{f' ({len(events)})' if events else ''}</summary>",
        "<p class='muted'>When the document defines an event and dates later claims by it "
        "(\u201ctwo days before the SEARCH\u201d), enter the event, its day and the words that "
        "define it. The audit reads only a whole day tied to a one-day event: the day of, the "
        "day before or after, or a number of days before or after. Every report lists the "
        "events you entered.</p>",
    ]
    if events:
        out.append(
            "<table><thead><tr><th>Event</th><th>Days</th><th>Where</th><th>Defined as</th>"
            "<th></th></tr></thead>"
        )
        for ev in events:
            days = ev.first_day.isoformat() + (
                "" if ev.one_day else f" to {ev.last_day.isoformat()}"
            )
            remove = (
                "<span class='muted'>Locked while the audit runs.</span>"
                if locked
                else page.form(
                    "/event/remove",
                    f"<input type='hidden' name='name' value='{e(ev.name)}'>"
                    "<button type='submit'>Remove</button>",
                    "inline",
                    back,
                    anchor="events",
                )
            )
            out.append(
                f"<tr><td>{q(ev.name)}</td><td>{e(days)}</td>"
                f"<td>{e(_where_short(conn, ev.paragraph_id))}</td><td>{q(ev.defined_as)}</td>"
                f"<td>{remove}</td></tr>"
            )
        out.append("</table>")
    if locked:
        return "".join(out) + "</details>"
    opts = "".join(
        f"<option value='{e(pid)}'>{e(_where_short(conn, pid))}</option>"
        for (pid,) in conn.execute("SELECT id FROM govdoc_paragraphs ORDER BY page, para_no")
    )
    out.append(
        page.form(
            "/event/add",
            "<label>Event, as the document writes it <input type='text' name='name' "
            "maxlength='120' placeholder='SEARCH' required></label> "
            "<label>First day <input type='date' name='first_day' required></label> "
            "<label>Last day <input type='date' name='last_day'></label> "
            f"<label>Paragraph {_select('paragraph', opts)}</label> "
            "<label>Words that define it, as the paragraph writes them "
            "<textarea name='defined_as' maxlength='2000' rows='2' required></textarea></label> "
            "<button type='submit'>Add event</button>",
            "box",
            back,
            anchor="events",
        )
    )
    return "".join(out) + "</details>"


def _not_in_paragraph(conn: sqlite3.Connection, c: Claim) -> str:
    """The words in capitals and the numbers a proposed claim writes and its paragraph does not,
    under the claim: a name the model may have added, or only a word it chose. "As written",
    because a 5 may stand there inside 9:05. The examiner decides."""
    if c.status.value != "proposed":
        return ""
    names = unwritten_names(conn, c.paragraph_id, c.text)
    if not names:
        return ""
    said = ", ".join(f"\u201c{q(n)}\u201d" for n in names)
    return (
        f"<p class='unwritten'>{said} {'is' if len(names) == 1 else 'are'} not in this"
        " paragraph as written.</p>"
    )


def _left_out_box(conn: sqlite3.Connection, left: LeftOut) -> str:
    """What the claim proposal left out (core/claims/left_out.py), folded under the claims: the
    paragraphs where a proposal was dropped, the paragraphs never read, each sentence no proposed
    claim came from, and each sentence whose claims leave part of it out. The dropped proposals'
    own words are not shown: they failed their check against the document."""
    if not (left.dropped or left.unclaimed or left.partly or left.unread):
        return ""
    n_drop = sum(len(d.why) for d in left.dropped)
    n_said = sum(len(u.sentences) for u in left.unclaimed)
    n_part = sum(len(p.sentences) for p in left.partly)
    counts = [
        *([f"{_n(n_drop, 'proposed claim')} left out"] if n_drop else []),
        *([f"{_n(len(left.unread), 'paragraph')} not read"] if left.unread else []),
        *([f"{_n(n_said, 'sentence')} with no proposed claim"] if n_said else []),
        *([f"{_n(n_part, 'sentence')} claimed in part"] if n_part else []),
    ]
    out = [
        f"<details class='fold' id='left-out'><summary>Not covered: {e(', '.join(counts))}"
        "</summary>"
    ]
    if left.dropped:
        out.append(
            "<h3>Proposed claims left out</h3><p class='muted'>Each failed a check against the "
            "document. Read the paragraph, and add the claim yourself if there is one.</p><ul>"
            + "".join(
                f"<li>{e(_where_short(conn, d.paragraph_id))}: "
                + e("; ".join(f"{n} left out because {why}" for why, n in Counter(d.why).items()))
                + ".</li>"
                for d in left.dropped
            )
            + "</ul>"
        )
    if left.unread:
        out.append(
            "<h3>Paragraphs not read</h3><ul>"
            + "".join(
                f"<li>{e(_where_short(conn, u.paragraph_id))}: "
                + (
                    "it already had a claim, so none was proposed."
                    if u.has_claim
                    else "the proposal did not reach it. Propose claims again to read it."
                )
                + "</li>"
                for u in left.unread
            )
            + "</ul>"
        )
    if left.unclaimed:
        out.append(
            "<h3>Sentences with no proposed claim</h3><p class='muted'>Many of these make no "
            "claim about the phones. If one does, add it yourself.</p><ul>"
            + "".join(
                f"<li>{e(_where_short(conn, u.paragraph_id))}"
                + "".join(f"<blockquote>{q(s)}</blockquote>" for s in u.sentences)
                + "</li>"
                for u in left.unclaimed
            )
            + "</ul>"
        )
    if left.partly:
        out.append(
            "<h3>Sentences claimed in part</h3><p class='muted'>These gave a proposed claim, but "
            "no claim from them says the words below each one. The comparison is of words, so a "
            "claim that says them wrongly is not listed.</p><ul>"
            + "".join(
                f"<li>{e(_where_short(conn, p.paragraph_id))}"
                + "".join(
                    f"<blockquote>{q(s)}</blockquote><p class='unsaid'>Not in a proposed claim: "
                    + "; ".join(f"\u201c{q(part)}\u201d" for part in parts)
                    + "</p>"
                    for s, parts in p.sentences
                )
                + "</li>"
                for p in left.partly
            )
            + "</ul>"
        )
    return "".join(out) + "</details>"


def _claim_paragraph(conn: sqlite3.Connection, c: Claim) -> str:
    """The paragraph a proposed claim was read from, folded under the claim's text, so the
    examiner can see what the claim left out before accepting it (claim extraction check X6:
    a claim right for its own words can be narrower than its paragraph). The text and place
    are the claim page's own (`_where`). Open for a claim Accept all leaves to be decided one
    by one; closed otherwise."""
    if c.status.value != "proposed":
        return ""
    where, text = _where(conn, c.paragraph_id)
    if not text:
        return ""
    held = waits_alone(conn, c.paragraph_id, c.text, c.claim_type)
    return (
        f"<details class='claim-para'{' open' if held else ''}>"
        f"<summary>Paragraph as printed ({e(where)})</summary>"
        f"<blockquote>{q(text)}</blockquote></details>"
    )


def _where_short(conn: sqlite3.Connection, paragraph_id: str) -> str:
    r = conn.execute(
        "SELECT page, para_no, label FROM govdoc_paragraphs WHERE id = ?", (paragraph_id,)
    ).fetchone()
    if r is None:
        return "paragraph not found"
    return f"p. {r[0]}, para {r[2] if r[2] else '#' + str(r[1])}"


def _claim_buttons(
    page: Page, cid: str, status: str, text: str, locked: bool, back: str = "/setup"
) -> str:
    """Accept, move up, move down and Remove sit on one row; Edit the wording opens below."""
    if locked:
        return "<span class='muted'>Locked while the audit runs.</span>"
    hidden = f"<input type='hidden' name='claim' value='{e(cid)}'>"
    accept = (
        ""
        if status in ("accepted", "edited")
        else "<button type='submit' name='status' value='accepted'>Accept</button>"
    )
    return (
        "<div class='claim-actions'>"
        + (
            page.form("/claim/edit", hidden + accept, "inline", back, f"claim-{cid}")
            if accept
            else ""
        )
        + page.form(
            "/claims/move",
            hidden + "<button type='submit' name='delta' value='-1' aria-label='Move up' "
            "title='Move up'>↑</button>"
            "<button type='submit' name='delta' value='1' aria-label='Move down' "
            "title='Move down'>↓</button>",
            "inline",
            back,
            f"claim-{cid}",
        )
        # A removed claim leaves the table, so its form comes back to the section instead.
        + page.form(
            "/claim/edit",
            hidden + "<button type='submit' name='status' value='removed'>Remove</button>",
            "inline",
            back,
            "claims",
        )
        + "</div><details><summary>Edit the wording</summary>"
        + page.form(
            "/claim/edit",
            hidden + "<input type='hidden' name='status' value='edited'>"
            f"<textarea name='text' rows='3' required>{e(text)}</textarea><br>"
            "<button type='submit'>Save</button>",
            back=back,
            anchor=f"claim-{cid}",
        )
        + "</details>"
    )
