# C5 — blind executable checks on real multi-turn trajectories

Run from data-agent. This is a research harness on top of AutoDataAgent. It does not install a default verifier or modify live user answers. The original run is saved under ../work/counter5. The report, per-turn audit and measured costs are in ../output/FYP-可执行反例盲测. Keep those files local. They include benchmark data, questions and traces. No credentials are required for offline audit.

## Re-evaluate the saved run without spending model calls

Use the project's Python environment with pandas, pytest and DuckDB 2.0.1 available. The recorded machine used .venv and an additional duckdb directory on PYTHONPATH. From PowerShell run

    .\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q -o addopts="" tests/test_counter5.py
    .\.venv\Scripts\python.exe -B -m research.counter5_audit
    .\.venv\Scripts\python.exe -B -m research.counter5_cost
    .\.venv\Scripts\python.exe -B -m research.counter5_secondary_audit
    .\.venv\Scripts\python.exe -B -m research.counter5_diagnostics

The audit checks hashes, payloads, fixed historical snapshots, model replies, SELECT outputs and deployed policy costs. A replay discrepancy is reported separately and does not rewrite the original outcome. Runtime measurements of the hand-coded solver vary on re-audit. Primary graded projections are in audit.json. turns.csv reports the three-valued verdict followed by raw agreement with the projected reference. An empty verdict is undetermined. In turns.csv each reviewer cost excludes the shared generator. cost.csv includes the generator once in each assisted strategy. Only columns explicitly named total include the original solve. SQL timers exclude failed execution durations when the tool did not return a timer. End-to-end CLI time is a sum over calls, including transport fallback. The measured time cannot be converted to a bill.

## Reproducing a new run

Use an isolated copy and a new work directory with no previous trial, fresh or dispute folders. Preserve the local selection.md, protocol.md, secondary.md and the pinned LongDS catalog under work/long4/catalog.json. The download module reuses the same allowlisted public mirror as the earlier pilot, verifies paths against the catalog, and records file hashes. No downloaded benchmark Python is executed. Check usage rights before redistribution. Do not overwrite the original run. An exact repeat now tests a seen cohort.

1. Run research.counter5_fetch. The layout was fixed from blind/*.json alone. Do not pass task.json, grade, rules or notes about known mistakes to a model.
2. In separate terminals launch research.counter5_live and research.counter5_transport first. A transport starts after the corresponding queue exists. Each transport uses the host's authorized CLI login and consumes quota. Never put analysis or grading in a privileged transport.
3. Launch research.counter5_review and research.counter5_transport review. When the initial stream is complete run research.counter5_live fresh and research.counter5_transport fresh. The original exports and first requests are matched byte for byte.
4. Before scoring, freeze the script digest map as trial/blind_lock.json. The script list is counter5_contract, counter5_fetch, counter5_grade, counter5_live, counter5_review, counter5_rules and counter5_transport, with .py suffixes and SHA-256 of each file. This map also records the independent referee's pre-score decisions. Keep lock files outside the model views.
5. The optional second-stage diagnostic runs research.counter5_dispute and research.counter5_dispute_bridge. It admits any pair of ordered results that differs beyond a numerical tolerance, including display-order differences. Generated checks, full resampling and arbitration are all charged. Never choose a winner with the gold label.
6. Run offline audits as above. Paired comparisons are conditional on the actual original histories. They do not evaluate counterfactual propagation past a repair. Read the manual disagreement review alongside the automatic scoring.

The first two stages are prospectively specified. Disagreement arbitration was added after all the checks returned no rows, before inspecting grades. The absence of a witness is not a passing semantic assertion.

The last diagnostic is specific to the observed E02 and U05 programs. It reproduces real denominator and rank differences without adding, dropping or perturbing data. Its interpretation fork and timing were chosen after grading and are excluded from recovery rates. In the raw audit, six saved answers are string timestamps compared against in-memory epoch milliseconds. The diagnostic checks all 48 final tables again using a common timestamp representation. Unordered probe output can differ in order across executions.
