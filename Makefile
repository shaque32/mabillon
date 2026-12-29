PY ?= python3

.PHONY: install lint fmt test changelog eval eval-model-free eval-case02 eval-signed-cases eval-zone-unanswered eval-fake eval-real eval-hostile validation-card check synth fixtures report stancedata

install:
	$(PY) -m pip install -e ".[dev]"

lint:
	ruff check .
	ruff format --check .

fmt:
	ruff check --fix .
	ruff format .

# PYTEST_ARGS passes extra options, e.g. PYTEST_ARGS=--durations=40 (CI prints test timings).
test:
	$(PY) -m pytest -q $(PYTEST_ARGS)

# The AI changelog in one view: docs/changelog/ entries newest first, then docs/CHANGELOG_AI.md.
changelog:
	$(PY) tools/changelog.py build

# The case01 assumption sheet: the signed copy once Arsh signs it, else the draft. Every run
# prints which one it used.
ASSUMPTION_SPEC ?= $(if $(wildcard eval/gold/case01/assumptions.jsonl),eval/gold/case01/assumptions.jsonl,eval/probe_draft/case01_assumptions.jsonl)

# The merge gate. Model-free: real assumptions (from the sheet), retrieval, checks, quote check
# and rules; a stand-in labels every retrieved record and a simulated expert accepts only the
# key evidence Arsh signed in gold (eval/simulated_expert.py). Gate: accuracy >= 0.80 and zero
# false supported on case01. The unreviewed run (0 supported by design) is reported beside it,
# then the red-team run, which fails if a structurally blocked claim goes supported, then
# case02, reported and never gated (it gates paying pilots, not merges).
eval: eval-model-free eval-hostile eval-case02 eval-signed-cases eval-zone-unanswered

eval-model-free:
	$(PY) -m eval.run_pipeline --mode model-free --assumption-spec $(ASSUMPTION_SPEC) --repeat
	$(PY) -m eval.run_eval --predictions eval/out/case01/model_free/unreviewed/predictions.jsonl --report-only
	$(PY) -m eval.run_eval --predictions eval/out/case01/model_free/predictions.jsonl

# case02, the hidden held-out case: the same model-free run, report-only, aggregate output only.
# Builders never read eval/synthetic/case02*, eval/out/case02/ or the case02 tests. It uses
# eval/gold/case02/ once Arsh signs it, else the drafts, and says which.
CASE02_GOLD ?= $(if $(wildcard eval/gold/case02/gold.jsonl),eval/gold/case02/gold.jsonl,eval/synthetic/case02/draft_gold.jsonl)
eval-case02:
	$(PY) -m eval.run_pipeline --case case02 --mode model-free
	$(PY) -m eval.run_eval --case eval/gold/case02 --gold $(CASE02_GOLD) --predictions eval/out/case02/model_free/predictions.jsonl --report-only

# case03 to case06 on their signed sheets: model-free, no expert, report only (not gated).
# The stand-in labeler finds no counter-records, so these show what the checks alone decide.
SIGNED_CASES ?= case03 case04 case05 case06
eval-signed-cases:
	@for c in $(SIGNED_CASES); do \
		echo "== $$c (signed sheet, model-free, no expert, report only)"; \
		$(PY) -m eval.run_pipeline --case $$c --mode model-free --expert none \
			--assumption-spec eval/gold/$$c/assumptions.jsonl --out eval/out/$$c/signed_sheet || exit 1; \
		$(PY) -m eval.run_eval --case eval/gold/$$c --gold eval/gold/$$c/gold.jsonl \
			--predictions eval/out/$$c/signed_sheet/predictions.jsonl --report-only || exit 1; \
	done

# Every run above answers the phone-zone question "Yes, it kept this zone" for each phone at
# case setup (core/audit/zone_hold.py). One line: what case01's unreviewed run and the signed
# cases decide with it unanswered, out of what they decided answered (eval/zone_unanswered.py).
eval-zone-unanswered:
	@$(PY) -m eval.zone_unanswered --cases case01 $(SIGNED_CASES)

# The pipeline on the eval stand-ins from eval/pipeline_fakes.py; not gated.
eval-fake:
	$(PY) -m eval.run_pipeline --mode fake --repeat
	$(PY) -m eval.run_eval --predictions eval/out/case01/fake/predictions.jsonl --report-only

# The real local model (stance labeler and AI reviewer) plus the simulated expert, on a machine
# with the model installed. Gated like make eval; the unreviewed run is reported.
eval-real:
	$(PY) -m eval.run_pipeline --mode real --assumption-spec $(ASSUMPTION_SPEC) --repeat
	$(PY) -m eval.run_eval --predictions eval/out/case01/unreviewed/predictions.jsonl --report-only
	$(PY) -m eval.run_eval

# Red team: real structure, worst-case model. Fails if a structurally blocked claim goes supported.
eval-hostile:
	$(PY) -m eval.run_pipeline --mode hostile --assumption-spec $(ASSUMPTION_SPEC)

# Validation card for the last model-free case01 run: error rates with Wilson 95% intervals
# (docs/validation/README.md). Report only; run `make eval-model-free` first.
validation-card:
	$(PY) -m eval.validation.card --gold eval/gold/case01/gold.jsonl \
		--predictions eval/out/case01/model_free/predictions.jsonl \
		--db eval/out/case01/model_free/case01.db \
		--run-json eval/out/case01/model_free/run.json --out eval/out/case01/model_free/card

# Offline HTML claims report for the last model-free run, after the simulated expert.
report: eval-model-free
	@echo "open eval/out/case01/model_free/report.html"

check: lint test eval

# Regenerate synthetic case01 (reports, draft affidavit, draft answer key, expected database).
synth:
	$(PY) -m eval.synthetic.generate --db eval/out/case01/case01.db

fixtures:
	$(PY) -m eval.synthetic.govdocs eval/fixtures/govdoc

# Baker's own stance model, phase 1 (eval/stancedata/README.md): the synthetic training items,
# the held-out test and dev splits, then the overlap check, which fails on any overlap with the
# probe set, case01, case02 or between training and held-out. Not part of make check.
STANCEDATA ?= eval/out/stancedata
stancedata:
	$(PY) -m eval.train.generate --n 12000 --seed 1 --out $(STANCEDATA)/train.jsonl
	$(PY) -m eval.heldout.generate --out-dir $(STANCEDATA)
	$(PY) -m eval.stancedata.contamination --out $(STANCEDATA)/contamination \
		--train $(STANCEDATA)/train.jsonl \
		--heldout $(STANCEDATA)/heldout_test.jsonl $(STANCEDATA)/heldout_dev.jsonl
