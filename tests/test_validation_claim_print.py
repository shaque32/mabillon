"""The validation driver on claims and phones with everything unusual
(eval/validation/claim_print.py): every claim must reach the filler word for word, whatever its
text holds. Synthetic data only."""

from __future__ import annotations

import json
import textwrap
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from core.contracts import DocKind
from core.db import apply_schema, connect
from core.ingest.govdoc import PdfGovDocIngester
from eval.synthetic.leapp import Lava
from eval.validation import claim_print, hickman_run, score_hickman

FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466"
LONG = "https://maps.example.com/@35.1,-78.2/data=" + "a1B2-c3D4_%7E" * 14 + "?q=x&z=1#top"

SAID = {
    "emoji only": "\U0001f602\U0001f602\U0001f602",
    "joined and toned emoji": f"{FAMILY} \U0001f44d\U0001f3fd \u2764\ufe0f "
    "\U0001f1fa\U0001f1f8 1\ufe0f\u20e3",
    "Chinese, Japanese, Korean": "\u4f60\u597d\uff0c\u5728\u54ea\u91cc\uff1f "
    "\u3053\u3093\u306b\u3061\u306f "
    "\uc548\ub155",
    "Cyrillic and Greek": "\u041f\u0440\u0438\u0432\u0435\u0442, \u043a\u0430\u043a "
    "\u0434\u0435\u043b\u0430? \u03ba\u03b1\u03bb\u03ae",
    "Hindi and Thai": "\u0928\u092e\u0938\u094d\u0924\u0947 \u0e2a\u0e27\u0e31\u0e2a\u0e14\u0e35",
    "Hebrew": "\u05e9\u05dc\u05d5\u05dd, \u05de\u05d4 \u05e9\u05dc\u05d5\u05de\u05da?",
    "Arabic with a time and an emoji": "\u0645\u0631\u062d\u0628\u0627 \u0641\u064a 5:30 "
    "\u0645\u0633\u0627\u0621 \U0001f600",
    "Hebrew among English": "ok \u05ea\u05d5\u05d3\u05d4!! see you \U0001f64f\U0001f3fc",
    "a long address": LONG,
    "a long Chinese run": "\u6211\u4eec\u4eca\u5929\u665a\u4e0a\u89c1" * 20,
    "marks on letters": "cafe\u0301 n\u0303 a\u0301\u0323 \u0301",
    "odd spaces and hyphens": "a\u00a0b\u200bc soft\u00adhyphen non\u2011breaking \u2014 dash",
    "capitals": "WHERE ARE YOU I HAVE BEEN WAITING HERE FOR TWO HOURS AND NOBODY CAME TO THE DOOR"
    " SO I AM GOING HOME NOW CALL ME",
    "list marks": "1. milk 2. eggs (a) yes * two - three II. A. NOTE:",
    "math letters and symbols": "\U0001d5db\U0001d5f6 \u2714 \u2605 \u20ac5 \u00bd \u2122",
}


def _read_back(tmp_path: Path, texts: list[str]) -> list[str]:
    """What stops the run for each claim: nothing, a paragraph that reads as something else, or
    one the filler reads in part."""
    claims = [
        {"claim_id": f"X{i}", "para_no": i, "text": t, "claim_type": "communication"}
        for i, t in enumerate(texts, 1)
    ]
    out = []
    with closing(connect(tmp_path / "c.db")) as conn:
        apply_schema(conn)
        pdf = hickman_run.render_affidavit(claims, tmp_path / "a.pdf")
        _, paras = PdfGovDocIngester(DocKind.AFFIDAVIT).ingest(pdf, conn)
        by_no = hickman_run.paragraph_parts(paras)
        for c in claims:
            parts = by_no[str(c["para_no"])]
            cut = hickman_run.paragraph_cut(conn, c, parts[0])
            out.append(hickman_run.paragraph_mismatch(c, parts) or ("cut" if cut else ""))
    return out


@pytest.mark.parametrize("kind", SAID)
def test_a_claim_reads_back_word_for_word(kind, tmp_path):
    # at many lengths, so that the quoted text meets the line's end in every way
    texts = [
        f"On March 1, 2024, {'SUBJECT-1 then ' * n}wrote \u201c{SAID[kind]}\u201d to SUBJECT-2."
        for n in range(8)
    ]
    texts += [f"SUBJECT-1 {'x' * n} sent {SAID[kind]}" for n in range(1, 90, 4)]
    assert _read_back(tmp_path, texts) == [""] * len(texts)


@pytest.mark.parametrize(
    "end",
    ["at 3:03 p.m. EDT.", 'reading "OK."', "to J.R. SMITH.", "in the U.S.", "re: well- known"],
)
def test_a_claims_last_words_never_read_as_a_heading(end, tmp_path):
    texts = [f"SUBJECT-1 {('alpha beta gamma ' * 12)[:n].strip()} {end}" for n in range(0, 190, 3)]
    assert _read_back(tmp_path, texts) == [""] * len(texts)


def test_text_the_readers_library_changes_still_stops_the_run(tmp_path):
    # pdfium itself reads the one character U+FB01 as "fi", and a character that stands for
    # several, such as the ellipsis, as several inside right-to-left text. No printing can save
    # those, and the run must never go on with a claim that reads as something else.
    got = _read_back(
        tmp_path, ["It read \ufb01ne.", "It read \u05e9\u05dc\u2026\u05d5\u05dd.", "Ok."]
    )
    assert "does not read as the claim's text" in got[0]
    assert "does not read as the claim's text" in got[1]
    assert got[2] == ""


def test_a_plain_claim_is_printed_as_before():
    text = "On March 1, 2024, SUBJECT-1 called SUBJECT-2 by phone and left a voicemail. " * 4
    assert claim_print.wrap(text, 86) == textwrap.wrap(text, 86)
    assert not claim_print._own_font(72, 'SUBJECT-1 wrote "caf\u00e9" for \u20ac5.')


@pytest.mark.parametrize("end", ["", ".", " \u2014", " ..."])
def test_claims_of_one_line_each_stay_apart_whatever_they_end_in(end, tmp_path):
    texts = [f"SUBJECT-1 {'called back ' * (n % 9)}{n}. then 7. left{end}" for n in range(1, 120)]
    assert _read_back(tmp_path, texts) == [""] * len(texts)


def test_a_word_of_too_many_different_characters_is_refused(tmp_path):
    word = "".join(chr(0x4E00 + i) for i in range(300))
    with pytest.raises(SystemExit, match="more than 255 different characters"):
        _read_back(tmp_path, [f"It read {word}."])


# ------------------------------------------------ the whole run, from the header to the score

ABROAD, ABROAD_WA = "+442079460958", "33612345678@s.whatsapp.net"
OWNER_I, OWNER_A = "+19195550102", "+19195550100"
ANDROID_SAID = ["\U0001f602", SAID["Hebrew"], SAID["Chinese, Japanese, Korean"]]
IPHONE_SAID = [*SAID.values(), "ok"]


def _iphone() -> Lava:
    lv = Lava(leapp="iLEAPP")
    for i, body in enumerate(IPHONE_SAID, 1):
        mine = i % 2 == 0
        row = {
            "Message Timestamp": f"2024-03-01T15:{i:02d}:00Z",
            "From Me": "1" if mine else "0",
            "Chat Contact ID": ABROAD,
            "Message": body,
            "Chat Participants": ABROAD,
            "Service": "iMessage",
            "Destination Caller ID": OWNER_I,
            "Message Row ID": str(i),
            "Chat ID": "1",
        }
        lv.add("sms", **row, **({} if mine else {"Sender": ABROAD}))
    lv.add(
        "callHistory",
        **{
            "Starting Timestamp": "2024-03-01T16:00:00Z",
            "Service Provider": "com.apple.Telephony",
            "Call Type": "Phone Call",
            "Call Direction": "Outgoing",
            "Phone Number": ABROAD,
            "Answered": "Yes",
            "Call Duration": "00:01:00",
        },
    )
    name = {"First Name": "Zo\u00eb \U0001f98b", "Last Name": "O\u2019\u738b-Smith"}
    lv.add("addressBook", **name, **{"Phone Numbers": ABROAD})
    row = {"Timestamp": "2024-03-02T17:00:00Z", "Direction": "Incoming", "From ID": ABROAD_WA}
    name = "\u0417\u043e\u044f \U0001f43b"
    lv.add("whatsAppMessages", **row, **{"Message": FAMILY, "Chat ID": "7", "Chat Name": name})
    return lv


def _android() -> Lava:
    """A phone that records no zone: the header states it."""
    lv = Lava(leapp="ALEAPP")
    for i, body in enumerate(ANDROID_SAID, 1):
        row = {
            "Date": f"2024-03-02T15:0{i}:00Z",
            "Type": "Sent" if i == 2 else "Received",
            "Address": OWNER_I if i == 1 else ABROAD,
            "Body": body,
            "MSG ID": str(i),
            "Thread ID": str(min(i, 2)),
        }
        lv.add("get_sms_mms", **row)
    lv.add(
        "get_calllog",
        **{
            "Call Date": "2024-03-02T18:00:00Z",
            "Phone Account Address": OWNER_A,
            "Phone Account Package": "com.android.phone",
            "Partner": ABROAD,
            "Raw Call Type (as stored)": "1",
            "Type": "Incoming",
            "Duration in Secs": "5",
            "Deleted": "0",
        },
    )
    name = "\u05d3\u05d5\u05d3 (work) / \u5f20\u4f1f"
    lv.add("contacts", **{"Display Name": name, "Phone Number": ABROAD})
    return lv


def _gold(claim: dict, keys: list[str], verdict: str) -> dict:
    return {
        **claim, "claim_type": "content", "cross_device": False, "gold_verdict": verdict,
        "core_assumptions": [], "key_evidence": keys, "trap": None, "rationale": "synthetic",
        "labeled_by": "test", "labeled_at": "2026-12-22T00:00:00Z",
    }  # fmt: skip


def test_two_unusual_phones_run_from_the_header_to_the_score(tmp_path):
    """Probe, both passes and the score, with other countries' numbers in the header, a stated
    zone, names and messages in other scripts and emoji, and claims that quote them all."""
    phones = {"v9i": _iphone(), "v9a": _android()}
    zips = {sid: lv.write_zip(tmp_path / f"{sid}.zip") for sid, lv in phones.items()}
    defs = {
        "SUBJECT-3": "+44 20 7946 0958",
        "SUBJECT-4": "+33 6 12 34 56 78",
        "phones": {
            "v9i": {"name": "TARGET PHONE", "owner": "SUBJECT-1", "zone": "America/New_York"},
            "v9a": {"name": "SECOND PHONE", "owner": "SUBJECT-2", "zone": "America/New_York"},
        },
    }
    said = [(b, f"lava:v9i:sms:{i}", "SUBJECT-1", "SUBJECT-3", i % 2 == 0)
            for i, b in enumerate(IPHONE_SAID, 1)]  # fmt: skip
    said += [(ANDROID_SAID[1], "lava:v9a:get_sms_mms:2", "SUBJECT-2", "SUBJECT-3", True)]
    said += [(FAMILY, "lava:v9i:whatsappmessages:1", "SUBJECT-1", "SUBJECT-4", False)]
    texts = [
        (
            f"On March 1, 2024, {a if mine else b} wrote \u201c{body}\u201d to {b if mine else a}.",
            key,
        )
        for body, key, a, b, mine in said
    ]
    texts += [
        (
            "On March 1, 2024, at 11:00 a.m. EST, SUBJECT-1 called SUBJECT-3.",
            "lava:v9i:callhistory:1",
        ),
        ("SUBJECT-3 is saved as \u05d3\u05d5\u05d3 (work) / \u5f20\u4f1f.", "lava:v9a:contacts:1"),
    ]
    claims = [
        {"claim_id": f"X{i:02d}", "page": 1, "para_no": i, "text": t, "claim_type": "communication"}
        for i, (t, _) in enumerate(texts, 1)
    ]
    path = tmp_path / "claims.jsonl"
    path.write_text("".join(json.dumps(c) + "\n" for c in claims), encoding="utf-8")
    header = tmp_path / "definitions.json"
    header.write_text(json.dumps(defs), encoding="utf-8")
    args = ["--claims", str(path), "--claims-sha256", hickman_run.sha256_file(path), "--fake"]
    args += ["--definitions", str(header)]
    for sid, z in zips.items():
        args += ["--phone", f"{sid}={z}", "--phone-sha256", f"{sid}={hickman_run.sha256_file(z)}"]
    assert hickman_run.main([*args, "--coverage-probe", "--out", str(tmp_path / "probe")]) == 0
    for run in ("pass1", "pass2"):
        assert hickman_run.main([*args, "--out", str(tmp_path / run)]) == 0
        record = json.loads((tmp_path / run / "run.json").read_text(encoding="utf-8"))
        assert record["claims"]["n"] == len(claims)
        assert record["cut_paragraphs"] == []
        assert [p["zone_set_by_examiner"] for p in record["phones"]] == [True, True]
    with closing(connect(tmp_path / "pass1" / "case.db")) as conn:
        linked = conn.execute(
            "SELECT l.person_id, a.identifier FROM identity_links l"
            " JOIN accounts a ON a.id = l.account_id ORDER BY 1, 2"
        ).fetchall()
        bodies = {b for (b,) in conn.execute("SELECT body FROM messages")}
    abroad = {(p[-1], ident) for p, ident in map(tuple, linked) if p[-1] in "34"}
    assert abroad == {("3", ABROAD), ("4", ABROAD_WA)}
    assert bodies == {*IPHONE_SAID, *ANDROID_SAID, FAMILY}

    keys = tmp_path / "keys"
    keys.mkdir()
    gold = [
        _gold(c, [key], "contradicted" if n % 3 == 0 else "supported")
        for n, (c, (_, key)) in enumerate(zip(claims, texts, strict=True))
    ]
    (keys / "gold.jsonl").write_text("".join(json.dumps(g) + "\n" for g in gold), "utf-8")
    out = tmp_path / "score"
    args = ["--results", str(tmp_path / "pass1" / "results.zip"), "--keys", str(keys)]
    args += ["--repeat", str(tmp_path / "pass2" / "results.zip"), "--plan", "v6"]
    for sid, z in zips.items():
        args += ["--phone", f"{sid}={z}"]
    assert score_hickman.main([*args, "--out", str(out)]) == 0
    first = tmp_path / "pass1" / "results.zip"
    again = tmp_path / "again.zip"  # the same run, packed once more
    with zipfile.ZipFile(first) as z, zipfile.ZipFile(again, "w") as w:
        for name in ("run.json", "case.db"):
            w.writestr(name, z.read(name))
    for own in (first, again):
        args[args.index("--repeat") + 1] = str(own)
        with pytest.raises(SystemExit, match="pass 1's own run"):
            score_hickman.main([*args, "--out", str(tmp_path / f"own-{own.stem}")])
    s = json.loads((out / "score.json").read_text("utf-8"))
    assert s["key_mapping"]["unmapped"] == []
    assert s["import_counts"]["pass"]
