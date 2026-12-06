## 2026-12-06: Pilot gate 9 re-scoped for Opus; cloud half timed on case01
- Changed: Arsh gave the go on 2026-12-06 to re-scope gate 9 (runtime measured) as proposed on
  2026-11-21: with Opus as the recommended choice for an ordinary case, the gate now asks for one
  timed synthetic case01 run on the cloud model plus one timed local case01 run on his 24 GB Mac
  for local mode, instead of a local run on the Mac and on a rented AWS g5. `docs/PILOT_GATES.md`
  records the new wording and the cloud half's numbers. The gate stays Not met until the Mac half
  is timed on current main.
- Where: branch claude/project-thread-a2qum8
- Verified: one run on 2026-12-06 (00:18:43Z to 00:34:10Z), main `dfee448`, from a 4-core Linux
  cloud container through the Anthropic API: `python -m eval.bench.cloud_steps` (Opus 5.5, medium
  effort), every model job of the cloud setup on the cloud model, timed as two separate
  measurements. Claim proposal: 66 s, 17 calls, recall 15 of 20 gold claims (53 proposed). Audit
  on the 20 gold claims (not the proposed ones; in the product an examiner reviews proposed claims
  first), with the model filling the assumptions and labeling stance (AI reviewer off, as in the
  product default): 859 s wall, 242 calls, 136 labels dropped because their quotes were not
  verbatim in the record, verdict accuracy 0.70 after the simulated expert, 0 false supported.
  Whole command 927 s wall (the two steps plus about 2 s of start-up and scoring), 259 calls, 0
  errors, 768,256 input and 66,027 output tokens, $4.39 at list prices on reported tokens (same
  order as the $4.59 of 2026-11-08). Synthetic data only. `make check` run on this branch.
- Open: one sample; network and API load vary, and calls ran one at a time. Not a figure for real
  cases or larger cases. The local Mac half is not timed on current main (the last full 14B case01
  on the M4 Mac took about 2 h 36 m on 2026-11-06, older code, from file times). The sheet-free
  accuracy after the simulated expert (0.70, the audit figure above) and claim recall (75%) are
  below the eval bars these steps were held to on 2026-10-15; this run measures time, not
  accuracy.
- Affects: performance (first timed case01 on the cloud model), customer-facing claims (pilot
  readiness); no capability or privacy change.
- Status doc: pending: section 11, after the gate count sentence, add "Gate 9 was re-scoped for
  Opus on 2026-12-06; its cloud half is timed (synthetic case01 on Opus 5.5: claim proposal 66 s,
  audit on the gold claims 859 s, $4.39, main dfee448, one run from a cloud container); the Mac
  local half is open."
