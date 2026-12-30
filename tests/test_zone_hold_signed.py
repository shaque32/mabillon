"""The independent proof of the phone-zone hold: eval/zone_hold_signed.py's reference, written
from the signed rule (2026-12-25, with the overseer's rulings of 2026-12-29) and not from
core/audit/zone_hold.py, finds on 60 fixed invented logs (one to three phones; stated, other,
examiner-given and no zones; claims naming one phone, two or none; unanswered, kept, other and
unknown answers) no difference from the product (a), no pass or fail a zone of a phone in
question would change (b), and no hold for a phone the check does not read (c). Synthetic data
only; no model, no network."""

from __future__ import annotations

from eval import zone_hold_signed


def test_product_hold_matches_the_signed_reference() -> None:
    got = zone_hold_signed.run(logs=60, seed=101, jobs=4)
    assert got["results"] > 0 and got["ref_held"] > 0
    assert (got["a"], got["b"], got["c"]) == (0, 0, 0), {
        k: got[k + "_lines"][:5] for k in ("a", "b", "c")
    }
