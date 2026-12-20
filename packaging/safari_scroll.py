"""Safari on the demo case: does an action land where the examiner took it?

Mabillon's pages run no script, so after a form the server redirects to the page with an anchor
(`/claim?id=D03#agent`) and a ledger link lands on its own row (`#lg-C10`). Chrome scrolls to
both; this checks Safari, the default browser on a pilot's Mac, through safaridriver (WebDriver
over HTTP, standard library only). The demo case is synthetic.

    sudo safaridriver --enable && safaridriver -p 4444 &
    python packaging/safari_scroll.py --demo http://127.0.0.1:8766 --driver http://127.0.0.1:4444

Prints one JSON line per step and a summary. Exit 1 if a step lands at the top of the page
(or the ledger at its first claim) when it should not.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ELEMENT = "element-6066-11e4-a52e-4f735466cecc"


class Driver:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        caps = {"capabilities": {"alwaysMatch": {"browserName": "safari"}}}
        for attempt in range(4):  # a fresh runner's first session can be refused
            try:
                self.sid = self._call("POST", "/session", caps)["sessionId"]
                return
            except urllib.error.HTTPError as err:
                print(json.dumps({"session": attempt, "error": err.read().decode()[:600]}))
                time.sleep(5)
        raise SystemExit("safaridriver refused every session")

    def _call(self, method: str, path: str, body: dict | None = None):  # noqa: ANN202
        data = json.dumps(body if body is not None else {}).encode() if method == "POST" else None
        if not self.base.startswith("http://127.0.0.1:"):
            raise SystemExit("safaridriver must be on 127.0.0.1")
        req = urllib.request.Request(  # noqa: S310 - checked above: http on this machine
            self.base + path, data=data, method=method, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
            return json.loads(r.read() or b"{}").get("value")

    def s(self, method: str, path: str, body: dict | None = None):  # noqa: ANN202
        return self._call(method, f"/session/{self.sid}{path}", body)

    def get(self, url: str) -> None:
        self.s("POST", "/url", {"url": url})
        time.sleep(0.8)

    def js(self, script: str):  # noqa: ANN202
        return self.s("POST", "/execute/sync", {"script": script, "args": []})

    def find(self, css: str) -> str | None:
        try:
            ref = self.s("POST", "/element", {"using": "css selector", "value": css})
            return ref.get(ELEMENT) or next(iter(ref.values()))  # Safari may use "ELEMENT"
        except Exception as err:  # noqa: BLE001 - not on the page
            body = err.read().decode()[:300] if isinstance(err, urllib.error.HTTPError) else ""
            print(json.dumps({"find": css, "error": str(err), "body": body}), flush=True)
            return None

    def click(self, el: str) -> None:
        refused = self.try_click(el)
        if refused:
            raise RuntimeError(f"safaridriver refused a click: {refused}")

    def try_click(self, el: str) -> str | None:
        """Click as a person would; return safaridriver's refusal instead of raising it."""
        try:
            self.s("POST", f"/element/{el}/click")
        except urllib.error.HTTPError as err:
            body = err.read().decode()[:300]
            print(json.dumps({"click": el, "error": str(err), "body": body}), flush=True)
            return body or str(err)
        time.sleep(1.2)
        return None

    def type(self, el: str, text: str) -> None:
        self.s("POST", f"/element/{el}/value", {"text": text})

    def keys(self, text: str) -> str | None:
        """Type into whatever has focus, key by key (WebDriver actions): unlike typing into an
        element, the driver does not scroll anything into view first. Returns safaridriver's
        refusal instead of raising it, as try_click does."""
        acts = [
            a
            for ch in text
            for a in ({"type": "keyDown", "value": ch}, {"type": "keyUp", "value": ch})
        ]
        try:
            self.s("POST", "/actions", {"actions": [{"type": "key", "id": "kb", "actions": acts}]})
            self.s("DELETE", "/actions")
        except urllib.error.HTTPError as err:
            body = err.read().decode()[:300]
            print(json.dumps({"keys": text, "error": str(err), "body": body}), flush=True)
            return body or str(err)
        return None

    def quit(self) -> None:
        try:
            self._call("DELETE", f"/session/{self.sid}")
        except Exception as err:  # noqa: BLE001 - the session may already be gone
            print(json.dumps({"quit": str(err)}), flush=True)


TYPED = "Safari check: agreed"  # what step 5 types into each reason box

STATE = """
const h = decodeURIComponent(location.hash.slice(1));
const t = h ? document.getElementById(h) : null;
const a = document.querySelector('aside.side');
const on = a && a.querySelector('li.on');
return {
  url: location.pathname + location.search + location.hash,
  y: Math.round(scrollY),
  target: h ? (t ? Math.round(t.getBoundingClientRect().top) : 'missing') : null,
  ledger: a ? Math.round(a.scrollTop) : null,
  open_row: on ? Math.round(on.getBoundingClientRect().top - a.getBoundingClientRect().top) : null,
  ledger_h: a ? Math.round(Math.min(a.getBoundingClientRect().bottom, innerHeight)
    - a.getBoundingClientRect().top) : null,
  height: innerHeight,
};
"""


def launch_link(base: str) -> str:
    """The running demo's launch link, from the screen key it keeps for this account in
    ~/.mabillon/screen/<port>.key (ui/screen_key.py)."""
    port = urllib.parse.urlsplit(base).port
    key = (Path.home() / ".mabillon" / "screen" / f"{port}.key").read_text(encoding="ascii")
    return f"{base}/open?key={key.strip()}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", default="http://127.0.0.1:8766")
    ap.add_argument("--driver", default="http://127.0.0.1:4444")
    args = ap.parse_args()
    demo = args.demo.rstrip("/")
    d = Driver(args.driver)
    out: list[dict] = []
    bad: list[str] = []

    def note(step: str, ok: bool | None = None, **extra: object) -> dict:
        st = d.js(STATE)
        row = {"step": step, **st, **extra}
        if ok is not None:
            row["ok"] = ok(st) if callable(ok) else ok
            if not row["ok"]:
                bad.append(step)
        print(json.dumps(row), flush=True)
        out.append(row)
        return st

    try:
        d.s("POST", "/window/rect", {"width": 1440, "height": 900, "x": 0, "y": 0})
        print(json.dumps({"safari": d.js("return navigator.userAgent")}), flush=True)
        d.get(launch_link(demo))  # sets the screen key, then shows the screen
        name = d.find("form.nameform input[type=text], form.nameform input:not([type])")
        if name:
            d.type(name, "Safari Check")
            d.click(d.find("form.nameform button"))
        opener = d.find("form[action='/case/open'] button")
        if opener:
            d.click(opener)

        # 1. A link straight to an anchor, as typed into the address bar.
        d.get(demo + "/claim?id=D03#agent")
        note("open D03#agent directly", lambda s: s["y"] > 0)

        # 2. Type a reason in the testability card, then accept (POST, 303 to #agent).
        d.get(demo + "/claim?id=D03")
        box = d.find("#agent input[name=reason]")
        if box is None:
            card = d.js("const a = document.getElementById('agent'); return a && a.innerText")
            note("D03 testability card", False, error="no undecided card", card=card)
        else:
            refused = d.try_click(box)
            before = note("D03 click the reason box", False if refused else None, error=refused)
            d.type(box, "Safari check: the names match")
            time.sleep(0.5)
            note("D03 typed a reason", lambda s, y=before["y"]: abs(s["y"] - y) < 40)
            accept = d.find("#agent button[name=decision][value=accept]")
            refused = d.try_click(accept) if accept else "no accept button"
            if refused:
                note("D03 accepted (redirect to #agent)", False, error=refused)
            else:
                note("D03 accepted (redirect to #agent)", lambda s: s["y"] > 0)

        # 3. The claim page's side ledger: open C10 from it.
        d.get(demo + "/claim?id=C01")
        link = d.find("aside.side .ledger a[href^='/claim?id=C10']")
        if link:
            # Scroll the ledger as a person would before clicking: C10's row in the middle of
            # it. A fixed scrollTop left the row under the ledger's top edge, and safaridriver
            # refuses a click on an element it cannot see (HTTP 400).
            scrolled = d.js(
                "const a = document.querySelector('aside.side'),"
                " l = a.querySelector(\".ledger a[href^='/claim?id=C10']\");"
                " a.scrollTop += l.getBoundingClientRect().top - a.getBoundingClientRect().top"
                " - a.clientHeight / 2; return Math.round(a.scrollTop)"
            )
            refused = d.try_click(link)
            if refused:
                note("C10 from the side ledger", False, scrolled=scrolled, error=refused)
            else:
                note(
                    "C10 from the side ledger",
                    lambda s: s["ledger"] and s["ledger"] > 0 and s["y"] < 40,
                    scrolled=scrolled,
                )

        # 4. Confirm a verdict from far down the page (POST, 303 to #verdict).
        d.get(demo + "/claim?id=C09")
        d.js("document.querySelectorAll('#verdict details').forEach(x => x.open = true); return 1")
        btn = d.find("form[action='/verdict'] button")
        if btn:
            refused = d.try_click(btn)
            if refused:
                note("C09 confirm verdict (redirect to #verdict)", False, error=refused)
            else:
                note("C09 confirm verdict (redirect to #verdict)", lambda s: s["y"] > 0)
                note(
                    "C09's row shows in the ledger after the form",
                    lambda s: 0 <= s["open_row"] and s["open_row"] + 40 <= s["ledger_h"],
                )

        # 5. Type a reason on a claim opened from the side ledger (#lg-<id> is the target).
        #    Arsh, 2026-12-09: the page jumped to the top at the first key typed.
        for claim, box_css in (
            ("D03", "#agent input[name=reason]"),
            ("C16", "form[action='/evidence/decide'] input[name=reason]"),
        ):
            d.get(demo + f"/claim?id={claim}#lg-{claim}")
            sel = json.dumps(box_css)
            placed = d.js(
                f"const b = document.querySelector({sel}); if (!b) return null;"
                " for (let x = b.closest('details'); x; x = x.parentElement.closest('details'))"
                " x.open = true;"
                " scrollBy(0, b.getBoundingClientRect().top - innerHeight / 2);"
                " return Math.round(scrollY)"
            )
            box = d.find(box_css) if placed is not None else None
            if box is None:
                note(f"{claim} from the ledger: reason box", False, error="no reason box")
                continue
            # Focus the box without the driver's click: safaridriver scrolls an element into view
            # before it clicks, honouring the page's scroll padding, so on the 2026-12-09 run the
            # click itself moved the window (400 -> 115) before a key was typed. The box is
            # already in view here, as it is when a person clicks it.
            focused = d.js(
                f"const b = document.querySelector({sel}); b.focus({{preventScroll: true}});"
                " return document.activeElement === b"
            )
            before = note(
                f"{claim} from the ledger: focus the reason box",
                lambda s, y=placed, f=focused: f is True and y > 0 and abs(s["y"] - y) < 40,
                placed=placed,
                focused=focused,
            )
            # key by key into the focused box, so only Safari's own keeping of the caret in
            # view can move the window (typing into an element scrolls it into view first)
            refused = d.keys(TYPED)
            time.sleep(0.5)
            # the window staying still proves nothing unless the keys reached the box
            value = d.js(f"return document.querySelector({sel}).value")
            note(
                f"{claim} from the ledger: typed a reason",
                lambda s, y=before["y"], v=value, r=refused: (
                    r is None and v == TYPED and s["y"] > 0 and abs(s["y"] - y) < 40
                ),
                value=value,
                **({"error": refused} if refused else {}),
            )

        # 6. Accept with the reason box empty, on a claim opened from the ledger: the browser
        #    shows the required box. Report only: no examiner has seen a jump here yet.
        #    A fresh load first: step 5 left C16's box filled, and the same URL with only its
        #    fragment would not reload, so the submit would send a real Accept.
        d.get("about:blank")
        d.get(demo + "/claim?id=C16#lg-C16")
        placed = d.js(
            "const b = document.querySelector("
            "\"form[action='/evidence/decide'] input[name=reason]\");"
            " if (!b) return {error: 'no reason box'};"
            " for (let x = b.closest('details'); x; x = x.parentElement.closest('details'))"
            " x.open = true;"
            " b.value = '';"
            " scrollBy(0, b.getBoundingClientRect().top - innerHeight / 2);"
            " const k = b.form.querySelector('button[value=accepted]');"
            " if (!k) return {error: 'no Accept button'};"
            " window.__submitError = null;"
            " setTimeout(() => { try { b.form.requestSubmit(k); }"
            " catch (err) { window.__submitError = String(err); } }, 0);"
            " return {placed: Math.round(scrollY)}"
        )
        time.sleep(1)
        st = d.js(STATE)
        err = d.js("return window.__submitError || null")
        print(
            json.dumps(
                {
                    "step": "C16 from the ledger: Accept with no reason (report only)",
                    **(placed or {"error": "no result"}),
                    **({"submit_error": err} if err else {}),
                    **st,
                }
            ),
            flush=True,
        )
        # 7. Motion that explains a change (ui/theme.py). Report only: a fold's content fades
        #    and slides in as it opens, and the item a form or link lands on lights up.
        d.get(demo + "/claim?id=C04")
        fold = d.js(
            "const x = [...document.querySelectorAll('main details')].find(e => !e.open);"
            " if (!x) return {error: 'no closed fold'};"
            " x.open = true;"
            " const c = getComputedStyle(x, '::details-content');"
            " return {supported: CSS.supports('selector(::details-content)'),"
            " opacity_at_open: c.opacity, transition: c.transitionProperty}"
        )
        time.sleep(0.6)
        fold["opacity_after"] = d.js(
            "const x = [...document.querySelectorAll('main details')].find(e => e.open);"
            " return x && getComputedStyle(x, '::details-content').opacity"
        )
        print(json.dumps({"step": "C04 a fold opens (report only)", **fold}), flush=True)
        d.get("about:blank")
        d.get(demo + "/claim?id=C09#verdict")
        lit = d.js(
            "const v = document.getElementById('verdict');"
            " return v && {animation: getComputedStyle(v).animationName,"
            " background: getComputedStyle(v).backgroundColor}"
        )
        print(
            json.dumps({"step": "C09#verdict lights up (report only)", **(lit or {})}), flush=True
        )
    finally:
        d.quit()
    print(json.dumps({"summary": {"steps": len(out), "landed_wrong": bad}}), flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
