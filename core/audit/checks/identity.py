"""Identity checks that need no model: one account behind several handles, saved contacts."""

from __future__ import annotations

import re

from core.audit.checks._common import (
    SERVICE_CHANNELS,
    CaseData,
    also_lines,
    fmt_key,
    fold_text,
    key,
    may_be_one_account,
    resolve_handle,
    sentences,
)
from core.audit.checks.base import TemplateCheck
from core.contracts import AssumptionParams, CheckOutcome, CheckResult, Fidelity


def _part_of(handles: list[str]) -> tuple[str, str] | None:
    """The first handle whose words stand whole inside another one ("Bee Two" in a group title
    that lists "Bee Two" and "Ay"), with that other one; None when there is none."""
    names = [(h, fold_text(h).strip().casefold()) for h in handles]
    ends = ",;/&\"'()"  # what a title puts between names; a dot or an underscore joins one
    for short, a in names:
        for long, b in names:
            if a and a != b and re.search(rf"(?<![^\s{ends}]){re.escape(a)}(?![^\s{ends}])", b):
                return short, long
    return None


def _ten_digits(number: str) -> str | None:
    """The ten digits of a North American number, with or without its 1; None for another."""
    digits = re.sub(r"\D", "", number)
    if number.strip().startswith("+") and not (len(digits) == 11 and digits[0] == "1"):
        return None
    digits = digits.removeprefix("1") if len(digits) == 11 else digits
    return digits if len(digits) == 10 and digits[0] in "23456789" else None


class SameAccountCheck(TemplateCheck):
    """Resolve each handle from the data (account names, thread titles, the sender text a
    report printed, saved phone contacts). Pass if every handle resolves to exactly one
    account id, the same one for all. Fail if each resolves to exactly one id and the ids
    differ, unless one handle is part of the other: the records then use the same words for
    both, as one account stored under two ids does when the name is missing on one row; or
    unless the two ids may be one account written two ways (`may_be_one_account`).
    Anything else is inconclusive. This is about accounts, never about people."""

    name = "same_account"
    # 1.0.2: a phone message service ('imessage') finds its accounts on an app named for a
    # service and on one holding several ("Native Messages"), as `resolve_handle` reads it from
    # contracts 0.10.0, and keys on two such apps are never told apart as different accounts
    # (Grok review on #289)
    # 1.0.3: a Skype id is one id with and without Skype's own "8:" before it (`norm_identifier`).
    # 1.0.4: a handle that is part of the other never tells two accounts apart (missing-record
    # check, 2026-12-24)
    # 1.0.8: nor do two spellings of one phone number, one address in two letter cases, a number
    # beside an address, or a name the export shows with no identifier (`may_be_one_account`); a
    # handle that is an account's own identifier names that account (`resolve_handle`).
    # 1.0.10: a handle the case gives another account too, by a saved contact or in other letters,
    # is not on one account for certain (`Party.also`)
    version = "1.0.10"

    def evaluate(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        (app,) = p.channels
        sources = data.sources_for(p.device_ids)
        resolved = [resolve_handle(data, h, app) for h in p.handles]
        searched = (
            f"Where {', '.join(repr(h) for h in p.handles)} appear on {app}: account names "
            "and identifiers, thread titles, printed sender text and saved phone contacts, in "
            f"{', '.join(data.sources)}."
        )
        notes = [n for r in resolved for n in r.notes]
        ids = [rid for r in resolved for rid in r.record_ids]
        if any(len(r.keys) != 1 for r in resolved):
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences("Not every handle resolves to exactly one account", notes),
                ids,
                sources,
            )
        keys = {next(iter(r.keys)) for r in resolved}
        if (
            len(keys) > 1
            and app.strip().lower() in SERVICE_CHANNELS
            and len({k[0] for k in keys}) > 1
        ):
            # a service's accounts sit on a phone-number app and on "Native Messages": the same
            # line can be stored on both, so keys on two of them are not different accounts
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(
                    f"The handles resolve to accounts on different apps that may hold {app}, "
                    "which this check cannot compare: "
                    + ", ".join(fmt_key(k) for k in sorted(keys)),
                    notes,
                ),
                ids,
                sources,
            )
        within = _part_of(list(p.handles)) if len(keys) > 1 else None
        if within is not None:
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(
                    f"The handles resolve to {', '.join(fmt_key(k) for k in sorted(keys))}, but "
                    f'"{within[0]}" is part of "{within[1]}", so the records may use one name for '
                    "both, and an account's name may be missing from the extraction",
                    notes,
                ),
                ids,
                sources,
            )
        pairs = [(a, b) for a in keys for b in keys if a < b]
        # every handle resolves to one account, so they are one account or they are not
        why = [w for a, b in pairs if (w := may_be_one_account(data, a, b))]
        if pairs and len(why) == len(pairs):
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(
                    f"The handles resolve to {', '.join(fmt_key(k) for k in sorted(keys))}, but "
                    f"{why[0]}, so they may be one account",
                    notes,
                ),
                ids,
                sources,
            )
        # the accounts each name may be on, those of `Party.also` among them: with one of them read
        # for the name, one account may be two and two may be one
        may = [r.keys | r.also.keys() for r in resolved]
        if any(r.also for r in resolved) if len(keys) == 1 else set.intersection(*may):
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(
                    f"The handles resolve to {', '.join(fmt_key(k) for k in sorted(keys))}, but "
                    "a name of theirs is on another account too, so whether they are one is open",
                    [x for r in resolved for x in also_lines(r)],
                    notes,
                ),
                ids,
                sources,
            )
        if len(keys) == 1:
            (k,) = keys
            outcome, line = CheckOutcome.PASS, f"Every handle resolves to {fmt_key(k)}"
        else:
            outcome = CheckOutcome.FAIL
            line = "The handles resolve to different accounts: " + ", ".join(
                fmt_key(k) for k in sorted(keys)
            )
        return self.done(assumption_id, outcome, searched, sentences(line, notes), ids, sources)


class ContactCheck(TemplateCheck):
    """Pass if the phone has a contact entry with exactly this name and the account's number,
    or, for a number or address no account in the case holds, the one the claim writes (the
    handle). A missing entry is inconclusive: contact lists can be filtered or edited."""

    name = "contact"
    # 1.1.0: reads the number or e-mail address the claim writes when no account holds it, and
    # never a contact the source files under another phone
    # 1.1.4: an account the export shows by name only is that one account (`account_key`)
    # 1.1.7: a name whose apostrophe is drawn another way is the same name (`fold_text`)
    version = "1.1.7"

    def evaluate(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        sources = data.sources_for(p.device_ids)
        name = p.quoted_text or ""
        if p.handles:
            number: str | None = p.handles[0].strip()
        else:
            account = data.accounts.get(p.account_ids[0])
            number = account.identifier if account else None
        kind = "address" if number is not None and p.handles and "@" in number else "number"
        searched = (
            f'Contacts named "{name}" on {", ".join(p.device_ids)}, for the {kind} '
            f"{number if number is not None else p.account_ids[0]}."
        )
        if number is None or len(sources) != 1:
            why = "the account is not in this case" if number is None else "no single source"
            return self.done(
                assumption_id, CheckOutcome.INCONCLUSIVE, searched, f"Not checked: {why}."
            )
        (source_id,) = sources

        def same(saved: str) -> bool:
            if kind == "address":  # the marks of an address are part of it
                return saved.strip().casefold() == number.casefold()
            wanted = key("Phone", number)
            if key("Phone", saved) == wanted:
                return not p.handles or bool(wanted[1])
            # the claim's own writing of a number, with or without the country's 1
            ten = _ten_digits(number) if p.handles else None
            return ten is not None and _ten_digits(saved) == ten

        same_name, exact = [], []
        for cid, on, cname, ident in data.conn.execute(
            "SELECT id, device_id, name, identifier FROM contacts WHERE source_id = ? ORDER BY id",
            (source_id,),
        ):
            if on is not None and on not in p.device_ids:
                continue  # another phone's contact in the same source
            if fold_text(cname or "").strip() != fold_text(name).strip():
                continue
            same_name.append(f"{cid} ({ident})")
            if same(ident):
                exact.append(cid)
        if exact:
            return self.done(
                assumption_id,
                CheckOutcome.PASS,
                searched,
                f'{source_id} has the contact "{name}" with {number}.',
                exact,
                [source_id],
            )
        found = "; ".join(same_name) if same_name else "no contact with that name"
        lines = [f"Found {found}", "Not found does not mean the entry never existed"]
        if data.sources[source_id].fidelity is not Fidelity.FULL_EXTRACTION:
            lines.append(f"{source_id} is a curated report, so its contact list may be incomplete")
        return self.done(
            assumption_id, CheckOutcome.INCONCLUSIVE, searched, sentences(lines), [], [source_id]
        )
