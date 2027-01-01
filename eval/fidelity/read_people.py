"""The People and accounts page, read whole: the first name the document uses for nobody yet, with
its paragraph and the accounts that carry it; every person with their accounts, the names on each,
how much of each every file holds and what an examiner answered; and the accounts tied to nobody.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose. The
question about an account that waits for an answer, a person's other names, a name set aside and a
case of more than three phone files are not known here: their words stay unread, and fail.
"""

from __future__ import annotations

from collections import defaultdict

from eval.fidelity.case_accounts import (
    Account,
    held_as,
    name_words,
    naming,
    reasons,
    same_name,
    unplaced,
)
from eval.fidelity.case_people import counted, listed
from eval.fidelity.case_standing import Own, day, goes, stack
from eval.fidelity.case_words import Claim, by_name
from eval.fidelity.page_tree import Node, fold
from eval.fidelity.read_claims import pill
from eval.fidelity.read_words import GO, PageReader, rule

FILES = 3  # the phone files that have a column each
ACCOUNTS = 12  # a person's accounts in view, when more than one past these fold
CARRIED = 8  # the accounts that carry the open name in view
NAMES = 6  # the names of an account in view
CLAIMS = 24  # the claims a line names
OTHERS = 200  # the accounts tied to nobody that are drawn
FINDER = "1.1.1"  # the version of the code that proposes accounts
OWNERS = "/setup?open=owners#owners"
SEARCHED = (
    "What was searched for these names: saved contacts, account names, one-to-one conversation"
    " titles, printed senders, user names, and messages where the user names themselves, in"
)
HOW = (
    "How Mabillon finds accounts for a name, and how to look again It proposes an account only"
    " where the records themselves put a form of the person's name on it: a saved contact, an"
    " account name, the title of a one-to-one conversation, the sender a report prints, a user"
    " name, or a message where the user names themselves. It compares letters. No AI is used, and"
    " nothing is ever merged: a proposal stays a proposal until you confirm it. It looks when you"
    " add a person or say who used a phone, not when you add a file. After adding a file, look"
    f" again. Look for accounts again The code that proposes them: identity-names {FINDER}."
)
ADD_NAME = (
    "Add another name Also called in the document ⟦For example SUBJECT-1, HAL⟧ Save names As the"
    " document writes it. The audit then reads it as this person. Mabillon does not search the"
    " phones for it."
)
REMOVE = (
    "Takes the name off this page, with its other names and the answers given for it. The audit"
    " log keeps a line. A person with a confirmed account cannot be removed."
)


def in_view[T](rows: list[T], most: int) -> tuple[list[T], list[T]]:
    """The rows in view and those in a fold; one left over is in view."""
    return (rows, []) if len(rows) <= most + 1 else (rows[:most], rows[most:])


class Known:
    """What the page needs of the case's people and accounts."""

    def __init__(self, r: PageReader) -> None:
        self.r, self.f, self.a = r, r.facts, r.accounts
        self.phones: dict[str, list[str]] = defaultdict(list)
        self.withdrawn: dict[str, str] = {}
        for x in r.words.stipulations:
            if x["status"] != "rejected":
                self.phones[x["person_id"]].append(x["subject_id"])
            else:
                self.withdrawn[x["person_id"]] = x["subject_id"]
        self.people = sorted(sorted(self.f.people), key=lambda p: bool(self.phones[p]))
        self.names = unplaced(r)
        self.reasons = reasons(r)
        self.links: dict[str, list[dict]] = {}
        for p in self.people:
            asked = self.a.carrying(self.f.people[p], self.phones[p])
            at = {i: k for k, x in enumerate(asked) for i in x.ids}
            mine = [x for x in r.words.links if x["person_id"] == p]
            mine.sort(key=lambda x: (at.get(x["account_id"], len(at)), x["account_id"]))
            self.links[p] = mine

    def said(self, person: str) -> str:
        """A person's name, with what tells them from another of the same name."""
        name = self.f.people[person]
        if sum(same_name(name, n) for n in self.f.people.values()) < 2:
            return name
        short = self.a.phone_shorts
        if self.phones[person]:
            return f"{name} (the {listed(short[d] for d in self.phones[person])}'s user)"
        if person in self.withdrawn:
            return f"{name} (withdrawn as the {short[self.withdrawn[person]]}'s user)"
        before = self.earlier(person)
        if before is None:
            return f"{name} (named in the document)"
        phones = listed(f"the {short[d]}" for d in before)
        return (
            f"{name} ({phones}'s earlier user)" if phones else f"{name} (an earlier phone's user)"
        )

    def earlier(self, person: str) -> list[str] | None:
        """The phones, still in the case, that somebody was the user of until another was named."""
        once = self.r.words.history.once_of(person)
        if once is None or self.phones[person] or person in self.withdrawn:
            return None
        return [d for d in once if d]

    def own(self, person: str) -> list[Account]:
        """The accounts of the phones a person is stipulated to have used, named ones first."""
        mine = [a for a in self.a.of.values() if set(a.phones) & set(self.phones[person])]
        return sorted(mine, key=lambda a: (not a.names, a.label.casefold()))

    def loose(self) -> list[Account]:
        """The accounts tied to nobody, by the first file that lists one."""
        tied = {x["account_id"] for x in self.r.words.links}
        used = {d for p in self.phones.values() for d in p}
        at = {s.id: i for i, s in enumerate(self.a.files)}
        rows = [a for a in self.a.of.values() if not tied & set(a.ids) and not used & set(a.phones)]
        first = {a.key: min(at[self.f.account_place[i][0]] for i in a.ids) for a in rows}
        return sorted(rows, key=lambda a: (first[a.key], a.label.casefold()))

    def answered(self, x: dict) -> str:
        """An examiner's answer about an account, who gave it, when and why."""
        if x["status"] == "proposed":
            return "inferred Proposed, not confirmed. Answer it"
        said = {
            "confirmed": "confirmed by",
            "rejected": "inferred Rejected.",
            "unresolved": "inferred Cannot tell yet.",
        }[x["status"]]
        who = str(x["decided_by"] or "").removeprefix("expert:")
        why = self.reasons.get(x["id"], "").strip()
        again = "Answer it" if x["status"] == "unresolved" else "Change"
        when = day(x["decided_at_utc"] or "")
        return f"{said} {who}, {when}{f': "{why}"' if why else '.'} {again}"


@rule("identities", "title")
def _title(r: PageReader, n: Node) -> object:
    return r.same(n, "People and accounts · Mabillon")


@rule("identities", "div.pg-identities")
def _people_page(r: PageReader, n: Node) -> object:
    """Every part of the page in its place, and no other."""
    k = Known(r)
    waits = any(x["status"] == "proposed" for x in r.words.links)
    if waits or not k.people or len(k.a.files) > FILES or len(r.words.docs) != 1:
        return GO  # this reader has no words for it
    want: list[tuple[str, str | None]] = [("header.k-head", _head(k))]
    want += [("div.ids-work", None)] if k.names else []
    want += [
        (
            "div.k-gh",
            f"People {len(k.people)} A phone's own accounts count as its user's, by stipulation."
            " Any other account counts as a person's only after you confirm it.",
        ),
        ("table.ids-t", None),
        ("p.k-limit", _searched(k)),
        (
            "form.ids-row",
            "Is a name in the document missing here? ⟦The name as the document prints it⟧ Add"
            " person",
        ),
        (
            "div.k-gh",
            f"Other accounts on the phones {len(k.loose())} Tied to nobody. If you know who used"
            " one, choose both here: you see the records for and against before you answer.",
        ),
        ("form.ids-row", None),
        ("div.k-folds", None),
    ]
    kids = stack(r, n, want)
    if len(kids) != len(want):
        return None
    if k.names:
        _question(r, kids[1], k)
    table, form, folds = kids[-6], kids[-2], kids[-1]
    _table(r, table, k)
    _pick(r, form, k)
    _loose(r, folds, k)
    return None


def _head(k: Known) -> str:
    out = "People and accounts Say which accounts each person in the government's document used."
    if k.names:
        return f"{out} {counted(len(k.names), 'name')} to place"
    if not k.r.words.links:
        return (
            f"{out} Nothing to decide here No account beyond each phone's own carries the name of a"
            " person here."
        )
    past = k.r.words.history
    at = day(past.audited)
    if any(past.since(x["decided_at_utc"] or "") for x in k.r.words.links):
        return f"{out} (an answer on this page was given after the audit of {at})"
    return (
        f"{out} Every question here is answered The audit of {at} used every answer on this page."
    )


def _searched(k: Known) -> str:
    """What was searched, and which files cannot show that a name is on no account."""
    names, of = [s.file for s in k.a.files], len(k.a.files)
    out = f"{SEARCHED} {listed(names)}."
    if cut := [s.file for s in k.a.files if s.fidelity == "curated_report"]:
        one = len(cut) == 1
        if len(cut) < of:
            out += f" {listed(cut)} {'is a curated report' if one else 'are curated reports'}"
        elif one:
            out += " It is a curated report"
        else:
            out += f" {'Both' if of == 2 else f'All {of}'} are curated reports"
        them = "it" if one else "them"
        out += (
            f": whoever made {them} chose which records went in, so names left out of {them} were"
            " not searched."
        )
    if new := [s.file for s in k.a.files if s.fidelity == "unknown"]:
        out += f" Mabillon cannot tell whether {listed(new, 'or')} holds every record."
    return f"{out} Not found does not mean there is no such account."


# ---------------------------------------------------------------- the open name


def _links_to(claims: list[Claim]) -> list[tuple[str, str]]:
    return [(c.id, f"/claim?id={c.id}") for c in claims]


def _some(claims: list[Claim]) -> str:
    more = f" and {len(claims) - CLAIMS} more" if len(claims) > CLAIMS else ""
    return ", ".join(c.id for c in claims[:CLAIMS]) + more


def _question(r: PageReader, n: Node, k: Known) -> None:
    """Who the first name nobody has yet is: its paragraph, its claims, the accounts that carry
    it, and the answers there are."""
    name, ids = k.names[0]
    claims = [r.words.claims[i] for i in sorted(ids, key=by_name)]
    first, carry = claims[0], k.a.carrying(name)
    box = stack(r, n, [("div.ids-left", None), ("section.ids-ans", None)])
    if len(box) != 2:
        return
    card = stack(r, box[0], [("section.k-card", None)])[:1]
    want: list[tuple[str, str | None]] = [
        ("h2", f"Who is {name}?"),
        (
            "p.ids-fact",
            "The document names this person, and nobody on this page has the name yet. Until you"
            " place it, the audit cannot check what a claim says about them.",
        ),
        ("a.ids-go", "Go to your answer"),
        ("div.ids-doc", None),
    ]
    shown, more = in_view(carry, CARRIED)
    if carry:
        are = "account on the phones carries" if len(carry) == 1 else "accounts on the phones carry"
        want.append(("h3", f"{len(carry):,} {are} a part of this name"))
        want.append(("ul.ids-acc", None))
        want += [("details.ids-rest", None)] if more else []
    else:
        want += [
            ("h3", "No account on the phones carries a part of this name"),
            (
                "p.ids-none",
                "What was searched stands under People. Claims that rest on who this person is"
                " stay Unproven unless you tie an account to them yourself.",
            ),
        ]
    kids = stack(r, card[0], want) if card else []
    if len(kids) != len(want):
        return
    here = [c for c in claims if c.paragraph == first.paragraph]
    rest = [c for c in claims if c.paragraph != first.paragraph]
    p = r.words.paragraphs[first.paragraph]
    said = ", ".join(f"{c.id} {pill(r, c)[0]}" for c in here)
    whose = "claim" if len(here) == 1 else "claims"
    doc: list[tuple[str, str | None]] = [
        ("p.k-doc", p.whole),
        (
            "p.k-src",
            f"The government's document, {r.place_of(p.id)}. This person's {whose}: {said}",
        ),
    ]
    doc += [("p.k-src", f"Also named in {_some(rest)}.")] if rest else []
    stack(r, kids[3], doc)
    goes(
        r,
        card[0].find("a"),
        [("Go to your answer", "#answer"), *_links_to([*here, *rest[:CLAIMS]])],
        card[0],
    )
    if carry:
        words = name_words(name)
        stack(r, kids[5], [("li", _carries(k, a, words)) for a in shown])
        if more:
            fold_ = [("summary", counted(len(more), "more account")), ("ul.ids-acc", None)]
            inner = stack(r, kids[6], fold_)
            stack(r, inner[-1], [("li", _carries(k, a, words)) for a in more])
    _answers(r, box[1], k, len(carry))


def _carries(k: Known, a: Account, words: list[str]) -> str:
    """An account that carries the name: the names that do, and how much of it each file holds."""
    held: list[str] = []
    for s in k.a.files:
        messages, calls = k.a.held.get((a.key, s.id), (0, 0))
        if messages or calls:
            short = held and messages and not calls
            held.append(f"{f'{messages:,}' if short else _amount(messages, calls)} in {s.file}")
    much = f"{', '.join(held)}." if held else "No message or call was read as from or to it."
    return f"{a.label} {held_as(a, words)} {much}"


def _amount(messages: int, calls: int) -> str:
    each = [(messages, "message"), (calls, "call")]
    return ", ".join(counted(n, noun) for n, noun in each if n)


def _answers(r: PageReader, n: Node, k: Known, carry: int) -> None:
    """The answers and what each does; none is chosen for the examiner."""
    new = "Added with no account."
    if carry == 1:
        new += " Mabillon then asks about the account that carries the name."
    elif carry:
        new += f" Mabillon then asks about the {carry:,} accounts, one at a time."
    if set(k.f.phones) - {d for p in k.phones.values() for d in p}:
        new += " If they used one of the phones, say so on Set up and run instead."
    form = stack(r, n, [("form.k-ask", None)])
    hidden = [("input", "")] * 4  # who it goes to, and the name it is about
    want = [
        ("button.vh", ""),
        *hidden,
        ("h3", "Your answer"),
        ("div.k-choices", None),
        ("button.primary", "Save my answer"),
        (
            "p.k-limit",
            'It counts from the next full audit. Until that runs, the claims read "Not current".'
            " A full audit can take hours, so answer everything on this page first.",
        ),
    ]
    kids = stack(r, form[0], want) if form else []
    if len(kids) != len(want):
        return
    name = kids[4].attrs.get("value", "")
    if fold(name) != k.names[0][0]:
        r.fault("wrong text", kids[4], name, f"the name the form answers for: {k.names[0][0]}")
    box = stack(
        r,
        kids[6],
        [
            ("label", f"⟦new⟧ A person not listed here yet {new}"),
            (
                "label",
                "⟦other⟧ Another name for someone here The audit then reads both names as one"
                " person.",
            ),
            ("div.ids-pick", None),
            (
                "label",
                "⟦none⟧ Not a person Set aside, and no verdict changes. For capitalized words such"
                " as TARGET PHONE.",
            ),
        ],
    )
    if len(box) == 4:
        stack(r, box[2], [("label", "Who is it?"), ("span.select", None)])
        _options(r, box[2], _whom(k))
    for x in kids[6].find("input"):
        if "checked" in x.attrs:
            r.fault("wrong text", x, f"{x.attrs.get('value')} chosen", "no answer chosen yet")


def _options(r: PageReader, box: Node, want: list[str]) -> None:
    around, lists = box.find("span", "select"), box.find("select")
    for x in (*around, *lists):
        r.shell(x)
    r.each(box, box.find("option"), ["Choose…", *want])
    if len(lists) != 1 or [x.kids for x in around] != [lists]:
        r.fault("unread text", box, r.said(box), "one list of answers and nothing beside it")
    elif len(lists[0].kids) != len(box.find("option")):
        r.fault("unread text", lists[0], r.said(box), "its answers alone")


def _whom(k: Known) -> list[str]:
    return [f"⟦{p}⟧{k.said(p)}" for p in k.people]


# ---------------------------------------------------------------- the people and their accounts


def _heads(k: Known, *first: str) -> list[str]:
    out = [*first, "Account", "Names on it"]
    for s in k.a.files:
        phones = [k.a.phone_shorts[d] for d, p in k.f.phones.items() if p.source == s.id]
        out.append(f"In {s.file} {listed(phones)}".strip())
    return out


def _cells(k: Known, a: Account, in_file: str = "") -> list[str]:
    """An account: what it is, the names on it, and how much of it each file holds."""
    first, more = in_view([n.text for n in a.names], NAMES)
    names = ", ".join(first) or "none"
    if more:
        names += f" {counted(len(more), 'more name')} {', '.join(more)}"
    out = [f"{a.label}{f' in {in_file}' if in_file else ''}", names]
    for s in k.a.files:
        none = "none read as from or to it" if s.id in a.files else "none"
        out.append(f"{s.file}: {_amount(*k.a.held.get((a.key, s.id), (0, 0))) or none}")
    return out


def _table(r: PageReader, n: Node, k: Known) -> None:
    """A part of the table for each person, in order, each once."""
    heads = _heads(k, "Person")
    parts = stack(r, n, [("thead", None), *[("tbody", None)] * len(k.people)])
    if len(parts) != len(k.people) + 1:
        return
    _top(r, parts[0], heads)
    for body, p in zip(parts[1:], k.people, strict=True):
        _person(r, body, k, p)


def _top(r: PageReader, n: Node, heads: list[str]) -> None:
    row = stack(r, n, [("tr", None)])
    if row:
        stack(r, row[0], [("th", x) for x in heads])


def _rows(k: Known, p: str) -> tuple[list[list[str]], list[list[list[str]]]]:
    """The rows of a person's accounts: those of their phones, then each one asked about with its
    answer under it. An account's rows go together."""
    each = [[_cells(k, a)] for a in k.own(p)]
    for x in k.links[p]:
        a = k.a.at[x["account_id"]]
        twice = sum(y["account_id"] in a.ids for y in k.links[p]) > 1
        file = k.f.file(k.f.account_place[x["account_id"]][0]) if twice else ""
        each.append([_cells(k, a, file), [k.answered(x)]])
    shown, more = in_view(each, ACCOUNTS)
    return [row for x in shown for row in x], more


def _person(r: PageReader, body: Node, k: Known, p: str) -> None:
    rows, more = _rows(k, p)
    if more:
        rows.append([])  # the fold, read by itself
    if not k.links[p]:
        rows.append([_none_found(k, p)])
    trs = stack(r, body, [("tr", None)] * len(rows))
    if len(trs) != len(rows):
        return
    first = [x for x in trs[0].kids if isinstance(x, Node)][:1]
    if not first:
        return
    for i, (tr, cells) in enumerate(zip(trs, rows, strict=True)):
        mine = [x for x in tr.kids if isinstance(x, Node)][i == 0 :]
        if cells:
            r.each(tr, mine, cells)
        elif mine:
            _more(r, mine[0], k, more)
    if first[0].attrs.get("rowspan") != str(len(rows)):
        r.fault("wrong text", first[0], first[0].attrs.get("rowspan", ""), f"{len(rows)} rows")
    _who(r, first[0], k, p)
    held = [f"/identities?link={x['id']}" for x in k.links[p]]
    words = [k.answered(x).rsplit(". ", 1)[-1] for x in k.links[p]]
    words = ["Answer it" if w.endswith("Answer it") else "Change" for w in words]
    links = [a for a in body.find("a") if a.up("th", "p") is None]
    goes(r, links, list(zip(words, held, strict=True)), body)


def _more(r: PageReader, cell: Node, k: Known, more: list[list[list[str]]]) -> None:
    box = stack(r, cell, [("details.ids-rest", None)])
    if not box:
        return
    want = [("summary", counted(len(more), "more account")), ("table.ids-t", None)]
    inner = stack(r, box[0], want)
    if len(inner) == 2:
        _small(r, inner[1], k, [row for x in more for row in x])


def _small(r: PageReader, n: Node, k: Known, rows: list[list[str]]) -> None:
    """A table of accounts with no person beside them."""
    parts = stack(r, n, [("thead", None), ("tbody", None)])
    if len(parts) == 2:
        _top(r, parts[0], _heads(k))
        trs = stack(r, parts[1], [("tr", None)] * len(rows))
        for tr, cells in zip(trs, rows, strict=False):
            r.each(tr, [x for x in tr.kids if isinstance(x, Node)], cells)


def _none_found(k: Known, p: str) -> str:
    if k.own(p):
        return "No other account found with this name or a part of it."
    none = "No account found with this name or a part of it."
    if a := k.a.saved(k.f.people[p]):
        return f"(a saved contact holds this name with the number of {a})"
    if k.phones[p]:
        return f"The files list no account as this phone's own. {none}"
    if not naming(k.r, k.f.people[p]):
        return none
    return (
        f"{none} Claims that rest on who this person is stay Unproven unless you tie an account to"
        " them, under Other accounts."
    )


def _who(r: PageReader, n: Node, k: Known, p: str) -> None:
    """A person: the name, how the case has them, the claims that name them."""
    phones, claims = k.phones[p], naming(r, k.f.people[p])
    before = k.earlier(p)
    if p in k.withdrawn and not phones:
        kind = (
            f"Was stipulated as the user of the {k.a.phone_names[k.withdrawn[p]]}. That is"
            " withdrawn on Set up and run."
        )
    elif before is not None:
        whose = listed(f"the {k.a.phone_names[d]}" for d in before)
        kind = (
            f"Was stipulated as the user of {whose or 'a phone no longer in this case'}, until"
            " another person was named on Set up and run."
        )
    elif phones:
        used = listed(f"the {k.a.phone_names[d]}" for d in phones)
        kind = f"Used {used}, stipulated on Set up and run. Not a finding."
    else:
        by = str(r.words.added_by.get(p, "")).removeprefix("expert:")
        kind = f"Named in the document. Added by {by}."
    want: list[tuple[str, str | None]] = [
        ("h3", k.said(p)),
        ("p", kind),
        (
            "p.cl",
            f"Named in {counted(len(claims), 'claim')}: {_some(claims)}"
            if claims
            else "No claim uses this name as the audit reads it (whole name or surname).",
        ),
        ("details.ids-more", ADD_NAME),
    ]
    if not phones and p not in k.withdrawn:
        sure = any(x["status"] == "confirmed" for x in k.links[p])
        how = (
            "A person with a confirmed account cannot be removed. Answer no for the account first."
            if sure
            else f"{REMOVE} Remove {k.f.people[p]}"
        )
        want.append(("details.ids-more", f"Remove this person {how}"))
    kids = stack(r, n, want)
    if kids and kids[0].attrs.get("id") != p:
        r.fault("wrong text", kids[0], kids[0].attrs.get("id", ""), p)
    to = [("stipulated on Set up and run", OWNERS)] if phones else []
    to = [("Set up and run", OWNERS)] if not phones and "Set up and run" in kind else to
    goes(r, n.find("a"), to + _links_to(claims[:CLAIMS]), n)


# ---------------------------------------------------------------- the accounts tied to nobody


def _pick(r: PageReader, n: Node, k: Known) -> None:
    """Every account and every person, to choose one of each."""
    kids = stack(
        r, n, [("label", Own("Account")), ("label", Own("Person")), ("button", "Show the records")]
    )
    if len(kids) != 3:
        return
    each = []
    for a in sorted(k.a.of.values(), key=lambda a: a.label.casefold()):
        name = f" · {a.names[0].text}" if a.names else ""
        phones = [f"the {k.a.phone_shorts[d]}" for d in dict.fromkeys(a.phones)]
        own = f" ({listed(phones)}'s own)" if phones else ""
        each.append(f"⟦{a.ids[0]}⟧{a.label}{name}{own}")
    for box, want in ((kids[0], each), (kids[1], _whom(k))):
        if len([x for x in box.kids if isinstance(x, Node)]) != 1:
            r.fault("wrong text", box, r.said(box), "one list of answers and nothing beside it")
        _options(r, box, want)


def _loose(r: PageReader, n: Node, k: Known) -> None:
    rows, note = k.loose(), ""
    of, holds = len(rows), "with their names and how much each file holds"
    title = f"All {of:,} accounts, {holds}"
    if of == 1:
        title = "The account, with its names and how much each file holds"
    elif of > OTHERS:

        def size(a: Account) -> int:
            return sum(sum(k.a.held.get((a.key, s.id), (0, 0))) for s in k.a.files)

        most = {a.key for a in sorted(rows, key=size, reverse=True)[:OTHERS]}
        rows = [a for a in rows if a.key in most]
        title = f"The {OTHERS} accounts with the most messages and calls, {holds}"
        note = f"The other {of - OTHERS:,} are in the list above, under Account."
    want: list[tuple[str, str | None]] = [("details", None)] if of else []
    kids = stack(r, n, [*want, ("details", HOW)])
    if not of or len(kids) != 2:
        return
    top = stack(r, kids[0], [("summary", title), ("div.in", None)])
    if len(top) != 2:
        return
    inner: list[tuple[str, str | None]] = [("table.ids-t", None)]
    inner += [("p.k-limit", note)] if note else []
    box = stack(r, top[1], inner)
    if box:
        _small(r, box[0], k, [_cells(k, a) for a in rows])
