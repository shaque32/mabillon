"""A first-time examiner's first case, walked in a real browser from an empty cases folder.

    python packaging/first_case_ui.py --base http://127.0.0.1:8770 --inputs /tmp/fc/inputs

The steps are the ones docs/PILOT_ONBOARDING.md section 4 gives an examiner, in its order:

 1. name       enter a name on the first page, in the form that makes the case
 2. new-case   make an encrypted case; the recovery key is shown once, then hidden
 3. files      import the government document (PDF) and the two phone reports, and answer the
               question about each phone's time zone
 4. cloud      choose the cloud with the statement it needs, and paste a key
 5. claims     let the case's AI propose claims, then accept them paragraph by paragraph
 6. owners     stipulate who used each phone
 7. audit      start the audit and wait for it to finish
 8. review     on one claim, accept the supporting items, re-run verdicts, confirm the verdict
 9. report     open the report and check what it must carry
10. lock       lock the case, then open it again with the passphrase

It clicks what a person clicks (a closed fold is opened by its summary, as a person would) and
fails on any page error, browser console error or HTTP error, or when a step does not end where
the onboarding says it does. Each step's time, clicks and page loads are printed, and with
--out written to first-case.json, with a screenshot after each step: a baseline for the human
usability test (docs/validation/first-case-test.md), not a measure of it.

Run it against `python -m eval.first_case_standin` (the real screen, scripted model answers, so
no model and no API spend), from a source checkout or from an installed copy's own Python.
Against a real `mabillon serve`, use --until cloud at most: from the claims step on, a real Fast
case sends the affidavit's paragraphs to Anthropic. Synthetic data only: the inputs are case01's.
Needs `playwright`, which Mabillon does not ship. Like packaging/smoke_ui.py it runs on its own,
without Mabillon beside it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Locator, Page, Request, sync_playwright

EXPERT = "Pat Examiner (synthetic)"
CASE = "United States v. Petrov (synthetic)"
PASSPHRASE = "first case walk, synthetic only"
# The format check's shape only. No model is called with it, because the stand-in replaces the
# cloud model (also when the installed copy serves it). Against a real `mabillon serve`, stop
# with --until cloud: from the claims step on, a real Fast case sends paragraphs to Anthropic.
DUMMY_KEY = "sk-ant-api03-first-case-walk-dummy-not-a-real-key"
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
STEPS = (
    "name",
    "new-case",
    "files",
    "cloud",
    "claims",
    "owners",
    "audit",
    "review",
    "report",
    "lock",
)


class Fail(SystemExit):
    def __init__(self, why: str) -> None:
        super().__init__(f"FAIL: {why}")


def need(ok: object, why: str) -> None:
    if not ok:
        raise Fail(why)


@dataclass
class Step:
    name: str
    seconds: float = 0.0
    clicks: int = 0
    pages: int = 0
    notes: list[str] = field(default_factory=list)


class Walk:
    """The browser page, with the counts a step reports."""

    def __init__(
        self,
        page: Page,
        base: str,
        inputs: Path,
        shots: Path | None,
        expect_pause: bool,
        claims: int | None = None,
    ) -> None:
        self.page, self.base, self.inputs, self.shots = page, base, inputs, shots
        self.expect_pause = expect_pause  # the stand-in pauses the first audit once
        self.claims = claims  # how many claims the case's AI must propose, when known
        self.recovery_key = ""  # as shown once when the case was made
        self.review_url = ""  # the claim the review step confirmed
        self.problems: list[str] = []
        self.step = Step("start")
        self.done: list[Step] = []
        page.on("pageerror", lambda e: self.problems.append(f"page error: {e}"))
        page.on(
            "console",
            lambda m: (
                self.problems.append(f"console {m.type}: {m.text}") if m.type == "error" else None
            ),
        )
        page.on("requestfailed", self._failed)
        page.on(
            "response",
            lambda r: (
                self.problems.append(f"HTTP {r.status}: {r.url}") if r.status >= 400 else None
            ),
        )
        page.on("load", lambda _: self._loaded())

    def _failed(self, request: Request) -> None:
        # Chromium ends a request that turns into a download with net::ERR_ABORTED; the report
        # step checks the saved file itself.
        if request.failure == "net::ERR_ABORTED" and "download=1" in request.url:
            return
        self.problems.append(f"request failed: {request.url} {request.failure}")

    def _loaded(self) -> None:
        self.step.pages += 1

    def run(self, name: str, body: Callable[[Walk], None]) -> None:
        self.step = Step(name)
        start = time.monotonic()
        try:
            body(self)
        except Fail as err:  # a server error is the likelier cause: name it with the symptom
            if self.problems:
                raise Fail(f"{err} (after: {'; '.join(self.problems)})") from err
            raise
        self.step.seconds = round(time.monotonic() - start, 1)
        need(not self.problems, f"{name}: " + "; ".join(self.problems))
        if self.shots is not None:
            self.page.screenshot(path=str(self.shots / f"{len(self.done) + 1:02d}-{name}.png"))
        self.done.append(self.step)
        s = self.step
        print(f"ok {name}: {s.seconds} s, {s.clicks} clicks, {s.pages} pages", flush=True)

    # ---------------------------------------------------------------- what a person does

    def reveal(self, target: Locator) -> None:
        """Open the closed folds around target, outermost first, by clicking their summaries."""
        for _ in range(4):
            if target.is_visible():
                return
            closed = target.locator("xpath=ancestor::details[not(@open)]")
            need(closed.count(), f"{target} is hidden, and not inside a closed fold")
            closed.first.locator("xpath=./summary").click()  # document order: outermost first
            self.step.clicks += 1
        need(target.is_visible(), f"{target} stays hidden after opening its folds")

    def click(self, target: Locator) -> None:
        self.reveal(target)
        target.click()
        self.step.clicks += 1
        self.page.wait_for_load_state()

    def fill(self, target: Locator, text: str) -> None:
        self.reveal(target)
        target.fill(text)

    def submit(self, form: Locator) -> None:
        self.click(form.locator("[type=submit]").last)

    def form(self, action: str, has: str = "") -> Locator:
        sel = f"form[action='{action}']" + (f":has({has})" if has else "")
        f = self.page.locator(sel)
        need(f.count() == 1, f"{self.page.url}: {f.count()} forms {sel}, wanted 1")
        return f

    def field(self, form: Locator, sel: str) -> Locator:
        """A field of form: inside it, or tied to it by its form attribute (Set up keeps where
        the AI runs, the statement, the key and the phones' users outside the forms that save
        them)."""
        inside = form.locator(sel)
        fid = form.get_attribute("id")
        if inside.count() or not fid:
            return inside
        return self.page.locator(f"{sel}[form='{fid}']")

    def text(self) -> str:
        return self.page.locator("body").inner_text()

    def says(self, *words: str) -> None:
        body = self.text()
        for w in words:
            need(w in body, f"{self.page.url} does not say {w!r}")

    def wait_for(self, path: str, done: Callable[[str], bool], seconds: float, what: str) -> str:
        """Reload path, as a person checking back would, until done(page text)."""
        end = time.monotonic() + seconds
        while True:
            self.page.goto(self.base + path)
            body = self.text()
            if done(body):
                return body
            need(time.monotonic() < end, f"{what} not done within {seconds:.0f} s")
            time.sleep(2)


# ---------------------------------------------------------------- the steps


def step_name(w: Walk) -> None:
    w.says("Start your first case", "Your name")
    w.fill(w.form("/case/new").locator("input[name=expert]"), EXPERT)


def step_new_case(w: Walk) -> None:
    f = w.form("/case/new")
    w.fill(f.locator("input[name=name]"), CASE)
    need(f.locator("input[name=encrypt]").is_checked(), "Encrypt is not ticked by default")
    w.fill(f.locator("input[name=passphrase]"), PASSPHRASE)
    w.fill(f.locator("input[name=passphrase2]"), PASSPHRASE)
    w.submit(f)  # saves the name too
    w.says(EXPERT, CASE)
    key = re.search(r"\b(?:[A-Z2-7]{4}-){7}[A-Z2-7]{4}\b", w.text())
    need(key, "no recovery key shown after making the encrypted case")
    w.recovery_key = key.group(0)
    w.submit(w.form("/case/recovery/done"))
    need(w.recovery_key not in w.text(), "the recovery key is still shown after 'written down'")


def _import(w: Walk, kind: str, path: Path) -> None:
    f = w.form("/case/import", f"input[name=kind][value={kind}]")
    w.reveal(f.locator("input[type=file]"))
    f.locator("input[type=file]").set_input_files(str(path))
    w.step.clicks += 1  # choosing the file
    w.submit(f)


def _zones(w: Walk, phones: int) -> None:
    """Answer the question about each phone's time zone, asked as soon as its file is in: case01's
    phones kept the zone their files state."""
    for left in range(phones, 0, -1):
        asked = w.page.locator("form[action='/device/zone-answer']:visible")
        n = asked.count()
        need(n == left, f"{n} phones wait for an answer about their time zone, wanted {left}")
        w.click(asked.first.get_by_text("Yes, it kept this zone", exact=True))
        w.submit(asked.first)
    w.says("Yes, it kept this zone, answered by " + EXPERT)


def step_files(w: Walk) -> None:
    inputs = w.inputs
    _import(w, "govdoc", inputs / "affidavit.pdf")
    reports = sorted(inputs.glob("*.xlsx"))
    need(reports, f"no phone reports (*.xlsx) in {inputs}")
    for r in reports:
        _import(w, "report", r)
    # Set up opens the step the case needs next; the files stay in step 1, at its own address.
    w.page.goto(w.base + "/setup?open=files#files")
    body = w.text()
    for p in [inputs / "affidavit.pdf", *reports]:
        need(p.name in body, f"Set up does not list {p.name}")
    _zones(w, len(reports))
    w.step.notes.append(
        f"{1 + len(reports)} files imported, and the time zones of {len(reports)} phones answered"
    )


def step_cloud(w: Walk) -> None:
    w.click(w.page.get_by_role("link", name="That is every file: go to step 2"))
    f = w.form("/cloud/case")
    w.field(f, "input[name=mode][value=fast]").check()
    w.field(f, "input[name=allowed]").check()
    w.step.clicks += 2
    w.submit(f)
    w.says("needs an AI key: paste it")
    for key, said in (
        ("my anthropic key", "is not an Anthropic key"),  # a first try a person might make
        (DUMMY_KEY, "this case uses Claude Opus 5.6, in the cloud"),
    ):
        f = w.form("/cloud/case")
        for kept in ("input[name=mode][value=fast]", "input[name=allowed]"):
            need(w.field(f, kept).is_checked(), f"the refused form came back without {kept}")
        w.fill(w.field(f, "input[name=api_key]"), key)
        w.submit(f)
        w.says(said)
        need(key not in w.page.content(), "the pasted key is shown back on the page")
    w.says("Stated by " + EXPERT)
    w.step.notes.append("a wrong key was refused with a plain message, then a key was saved")


def step_claims(w: Walk) -> None:
    w.submit(w.form("/claims/propose"))
    w.wait_for("/setup", lambda b: "is reading the document" not in b, 300, "claim proposal")
    m = re.search(r"\b0 of (\d+) decided", w.text())
    need(m, "no claims to decide after the proposal: " + w.text()[:400])
    total = int(m.group(1))
    if w.claims is not None:
        need(total == w.claims, f"{total} claims proposed, wanted {w.claims}")
    # One button accepts what a paragraph's claims say and opens the next paragraph. It leaves
    # some for the examiner, each with a button of its own: a claim that does not say which record
    # it means (core/claims/guard.py), leaves out a limit its paragraph gives
    # (core/claims/limits.py) or writes a name its paragraph does not (core/claims/left_out.py).
    together = w.page.locator("form[action='/claims/accept']")
    alone = w.page.locator("form[action='/claim/edit']:has(input[name=status][value=accepted])")
    presses = one_by_one = 0
    while presses < total:
        if together.count():
            w.submit(together)
        elif alone.count():
            w.submit(alone.first)
            one_by_one += 1
        else:
            break
        presses += 1
    w.says(f"all {total} claims are accepted")
    w.step.notes.append(
        f"{total} claims proposed and accepted in {presses} presses"
        + (f", {one_by_one} of them one by one" if one_by_one else "")
    )


def step_owners(w: Walk) -> None:
    owners = json.loads((w.inputs / "owners.json").read_text(encoding="utf-8"))
    w.click(w.page.get_by_role("link", name="Go to step 4: who used each phone"))
    f = w.form("/stipulate")
    for source, person in owners.items():
        w.fill(w.field(f, f"input[name='person.dev:{source}']"), person)
    w.submit(f)
    body = w.text()
    for person in owners.values():
        need(person in body, f"Set up does not show {person} as a stipulated user")


def step_audit(w: Walk) -> None:
    w.submit(w.form("/audit/start"))

    def ended(b: str) -> bool:  # what Audit progress says over an audit that is over
        ends = (
            "The audit is finished",
            "The audit did not start",
            "The audit is paused",
            "stopped the audit",
            "The audit stopped",
        )
        return any(x in b for x in ends)

    body = w.wait_for("/run", ended, 600, "the audit")
    paused = re.search(r"The audit is paused [^.]+", body)  # after how many claims
    if paused:
        need(w.expect_pause, "the audit paused: " + body[:600])
        need("No other AI filled in" in body, "the pause does not say the case kept one model")
        w.step.notes.append(paused.group(0))
        w.expect_pause = False
        w.submit(w.form("/audit/start"))  # Resume the audit
        body = w.wait_for("/run", ended, 600, "the resumed audit")
        need("The audit is paused" not in body, "the resumed audit paused again: " + body[:600])
    need(not w.expect_pause, "the stand-in was to pause the audit, and it did not")
    m = re.search(r"Where the (\d+) claims stand", body)
    if "The audit is finished" not in body or not m:  # with the reason, which the page folds
        folded = w.page.locator("main").text_content() or ""
        note = re.search(r"Note in the log(.{0,400})", folded, re.S)
        why = f"note in the log: {note[1]}" if note else "no note in the log"
        need(False, f"the audit did not finish ({why}): {body[:600]}")
    stand = [
        f"{x.locator('.n').inner_text()} {x.locator('.verdict').inner_text()}"
        for x in w.page.locator("main .rn-stand > li").all()
    ]
    w.step.notes.append(f"{m.group(1)} claims audited ({', '.join(stand)})")


REVIEW_CLAIM = 'contains a contact named "Marc Garage"'  # one record supports it (case01 C01)


def step_review(w: Walk) -> None:
    w.click(w.page.get_by_role("link", name="Claims", exact=True))
    card = w.page.locator("main li, main article, main tr").filter(has_text=REVIEW_CLAIM).first
    w.click(card.get_by_role("link").first)
    w.says("Support found: do you agree?")
    w.review_url = w.page.url
    accepted = 0
    accept = "form[action='/evidence/decide'] button[value=accepted]"
    for _ in range(20):  # each decision reloads the page; decided items no longer offer Accept
        # the evidence viewer shows one open item at a time; the others wait behind its pickers
        open_supports = [
            item
            for item in w.page.locator("main article.v-item")
            .filter(has_text="if this record supports")
            .all()
            if item.locator(accept).count()
        ]
        if not open_supports:
            break
        item = open_supports[0]
        if not item.locator(accept).is_visible():
            pick = item.locator("xpath=preceding-sibling::input[@name='vpick'][1]")
            w.click(w.page.locator(f"label[for='{pick.get_attribute('id')}']:visible").first)
            need(item.locator(accept).is_visible(), "picking an item does not show its Accept")
        f = item.locator("form[action='/evidence/decide']")
        w.fill(f.locator("input[name=reason]"), "Matches the contacts sheet (synthetic walk).")
        w.click(f.locator("button[value=accepted]"))
        accepted += 1
    need(accepted, "no supporting item to accept on " + w.page.url)
    w.step.notes.append(f"{accepted} supporting item(s) accepted, verdict confirmed")
    w.says("Verdicts are out of date")
    w.submit(w.form("/redecide"))
    w.says("Supported (expert-confirmed)")
    f = w.form("/verdict", "input[name=action][value=confirm]")
    w.fill(f.locator("input[name=note]"), "Checked against the contacts sheet (synthetic walk).")
    w.submit(f)
    w.says("Supported (expert-confirmed)", f"Verdict confirmed by {EXPERT}")


def step_report(w: Walk) -> None:
    inputs = w.inputs
    w.click(w.page.get_by_role("link", name="Report", exact=True))
    with w.page.expect_download() as dl:
        w.page.get_by_role("link", name="Save the report", exact=True).click()
        w.step.clicks += 1
    saved = Path(dl.value.path())
    html = saved.read_text(encoding="utf-8")
    need(len(html) > 10_000, f"the saved report is only {len(html)} bytes")
    for p in [inputs / "affidavit.pdf", *sorted(inputs.glob("*.xlsx"))]:
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        need(sha in html, f"the saved report does not carry {p.name}'s SHA-256")
    for words in (CASE, EXPERT, "Supported (expert-confirmed)", "stipulat"):
        need(words in html, f"the saved report does not say {words!r}")
    need(re.search(r"rules \d+\.\d+\.\d+", html), "the saved report names no rule version")
    w.step.notes.append(f"report saved, {len(html) // 1024} KB")
    if w.shots is not None:
        (w.shots / "report.html").write_text(html, encoding="utf-8")
    w.click(w.page.get_by_role("link", name="Read the report", exact=True))
    w.says("Mabillon claims report")
    w.click(w.page.get_by_role("link", name="Back to the case").first)


def _unlock(w: Walk, secret: str) -> None:
    f = w.form("/case/open")
    w.fill(f.locator("input[name=passphrase]"), secret)
    w.submit(f)


def step_lock(w: Walk) -> None:
    for secret in (PASSPHRASE, w.recovery_key):
        w.page.goto(w.base + "/setup")
        w.submit(w.form("/case/lock"))
        w.says("Locked", "Unlock and open")
        _unlock(w, "not the passphrase at all")
        w.says("does not open this case", "Unlock and open")
        _unlock(w, secret)
        w.says("Unlocked and opened", CASE)
        w.page.goto(w.review_url)
        w.says("Supported (expert-confirmed)", f"Verdict confirmed by {EXPERT}")
    w.step.notes.append("opened with the passphrase, then with the recovery key")


STEPS_BODY: dict[str, Callable[..., None]] = {
    "name": step_name,
    "new-case": step_new_case,
    "files": step_files,
    "cloud": step_cloud,
    "claims": step_claims,
    "owners": step_owners,
    "audit": step_audit,
    "review": step_review,
    "report": step_report,
    "lock": step_lock,
}


def wait_up(base: str, seconds: float = 90) -> str:
    """Wait until the screen answers and its key is written; return its launch link (the same
    way packaging/smoke_ui.py finds a running Mabillon's screen key)."""
    need(base.startswith("http://127.0.0.1:"), f"{base} is not a Mabillon on this computer")
    key_file = Path.home() / ".mabillon" / "screen" / f"{urlsplit(base).port}.key"
    end = time.monotonic() + seconds
    last = "no answer"
    while True:
        try:
            with NO_PROXY.open(base + "/cases", timeout=5) as r:
                need(False, f"{base}/cases answered {r.status} without the screen key")
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code == 403 and key_file.exists():
                return f"{base}/open?key={key_file.read_text(encoding='ascii').strip()}"
        except OSError as e:
            last = repr(e)
        need(
            time.monotonic() < end,
            f"no screen with a key at {base} within {seconds:.0f} s ({last})",
        )
        time.sleep(1)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--base", default="http://127.0.0.1:8770")
    p.add_argument("--inputs", type=Path, required=True, help="affidavit.pdf and *.xlsx reports")
    p.add_argument("--until", choices=STEPS, default=STEPS[-1], help="last step to run")
    p.add_argument("--out", type=Path, help="folder for first-case.json and screenshots")
    p.add_argument(
        "--expect-pause",
        action="store_true",
        help="the server pauses the first audit (stand-in --cloud-pause-after): resume it",
    )
    p.add_argument(
        "--claims",
        type=int,
        help="how many claims must be proposed, held ones included (the stand-in proposes the"
        " 20 signed claims in eval/gold/case01/gold.jsonl)",
    )
    p.add_argument("--chrome", action="store_true", help="use this machine's Google Chrome")
    p.add_argument("--executable", help="a Chromium binary to use instead of Playwright's own")
    a = p.parse_args(argv)
    if a.out is not None:
        a.out.mkdir(parents=True, exist_ok=True)
    launch = wait_up(a.base)
    with sync_playwright() as pw:
        opts: dict[str, object] = {"channel": "chrome"} if a.chrome else {}
        if a.executable:
            opts["executable_path"] = a.executable
        browser = pw.chromium.launch(**opts)  # type: ignore[arg-type]
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_default_timeout(30_000)
        page.goto(launch)
        w = Walk(page, a.base, a.inputs, a.out, a.expect_pause, a.claims)
        try:
            for name in STEPS[: STEPS.index(a.until) + 1]:
                w.run(name, STEPS_BODY[name])
        finally:
            summary = {"steps": [asdict(s) for s in w.done], "until": a.until}
            summary["total_seconds"] = round(sum(s.seconds for s in w.done), 1)
            summary["total_clicks"] = sum(s.clicks for s in w.done)
            if a.out is not None:
                (a.out / "first-case.json").write_text(json.dumps(summary, indent=2) + "\n")
            browser.close()
    print(
        f"PASS: {len(w.done)} steps, {summary['total_clicks']} clicks, "
        f"{summary['total_seconds']} s",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
