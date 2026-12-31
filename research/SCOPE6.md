# C6 · Scope of reused historical results

This is a local AutoDataAgent research pilot. Its pinned cohort, traces, and scope audit are under ../work/scope6. The Chinese report, per-turn data and measured costs are in ../output/FYP-历史结果覆盖盲测. No change to the production verifier. No publication of benchmark inputs or user data is needed.

## What is frozen

selection.md preceded acquisition of the questions. protocol.md preceded any model outcome. scope6_contract.py fixes public response shapes. A separate assessor wrote opportunities.md before seeing reference answers, then prepared scope6_grade.py. Another role wrote scope6_rules.py using only CSV and prompts. These are kept out of inference. The task CSVs come from the public LongDS v1.1 revision and the existing long4 catalog. One task explicitly asks to skip malformed CSV records. The malformed row numbers are in input/R.manifest.json. W uses DuckDB rowid from serial CSV import. B contains six tables, one auxiliary Netflix table may overlap a previously seen source. The questions are new to the project.

The primary intervention compares strategies on identical frozen first histories. It does not simulate compounding benefits after repair. The prior answer tables contain real responses including any mistakes. The raw path uses the previous pilot's Orchestrator, planner, artifact and verification code. Its test-process adapter supplies a DuckDB schema profile for the physical .db container rather than invoking the SQLite profiler. The transport accepts only prompt text to ephemeral CLI sessions. The reviewer executes permitted SELECT statements in a restricted DuckDB connection. A query cannot see future data, other proposals, scores or unapproved files. Never pass a task.json, offline audit, opportunities.md or grading feedback to the model.

## Offline verification

From data-agent use the project .venv with DuckDB 2.0.1 and SQLGlot 28.10.1. If using separate library directories, add the DuckDB and SQLGlot directories to PYTHONPATH. No model or network access is needed for offline verification.

    .\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q -o addopts="" tests/test_scope6.py
    .\.venv\Scripts\python.exe -B -m research.scope6_audit
    .\.venv\Scripts\python.exe -B -m research.scope6_bounds
    .\.venv\Scripts\python.exe -B -m research.scope6_equivalence
    .\.venv\Scripts\python.exe -B -m research.scope6_frontier
    .\.venv\Scripts\python.exe -B -m research.scope6_union
    .\.venv\Scripts\python.exe -B -m research.scope6_sensitivity
    .\.venv\Scripts\python.exe -B -m research.scope6_summary

The main audit seals completed outputs before loading the reference projection and hand-written solver, checks hashes and model views, replays queries, and verifies the raw and historical tables. It rewrites the derived tables and re-times the direct solver. Archive the original report before re-timing. Equivalence and frontier reuse existing completed local measurements. For new timings use a separate copy. Verification artifacts include the independent prefix reuse and first-occurrence CTE experiments documented in exact.md, compact.md, lexical.md and pairs.md. The union demonstration is retrospective, specific to the existing B07/B08 plans, and never supplied to the live model.

For the two principal cache experiments on a separate copy run research.scope6_exact --rounds 4 --write and research.scope6_compact --rounds 4 --write. The latter physically persists the tables, so check available space first. The companion scope6_pairs.py starts each integrated repetition empty. Benchmarks are paired comparisons within each run, never additions across separate runs.

## Re-running model experiments

Do not overwrite or resume a sealed experiment. To reproduce on the now-seen cohort use a fresh, isolated project copy with the original long4/catalog.json, scope6/selection.md, protocol.md and opportunities.md, the locked research code and authorized CLI login. These commands use real model quota. Downloads should respect LongDS and the original data licenses.

1. Run research.scope6_fetch. The optional scope6_tags module resumes only the same pinned book_tags.csv after a slow transfer. Verify .origin hashes. Run "from research.scope6_live import I,KEYS,prepare; I.mkdir(); [prepare(f) for f in KEYS]" under the same Python. Each task is indexed as an eight-turn blind question stream.
2. Launch research.scope6_live then research.scope6_bridge first in another terminal once trial/first exists. The profiler and query tool are local to this process. At most three actions per question. All families proceed independently in chronological order.
3. Launch research.scope6_cache. It saves full named CTEs and supported before-cut alternatives without modifying delivered answers. No proof of domain coverage follows from the absence of a syntax marker. The companion scope6_equivalence process can validate each snapshot independently.
4. Launch research.scope6_review and research.scope6_bridge review in separate terminals. Every role gets original and historical inputs and the same prior cache. Fresh cache solving omits the current answer and its producer. Other roles receive the current trace and current materializations too. They can probe or submit replacements. The full-cache independent solve and all three reviews have the same action cap.
5. After both queues finish, run the offline audit. For fresh repetitions move supplemental scripts to the same revision after checking the recorded script hashes. Use the saved script list to distinguish prospective model-facing modules from post-hoc diagnostics.

## Cost and interpretation

The main bank is a real disk-backed reconstruction of complete successful named stages and supported pre-cut alternatives. Its build timer covers parsing, computation, database creation, writes, checkpoint and close. Checksums, research logging, repeated validation, transient copies of immutable raw sources, benchmark scoring and offline model-development costs are separate from operational charges. Opening a query includes attaching banks; attach time is already inside tool time. SQL and model cost are different units. The fair matched cost includes the common initial solve once. The speed of the experimental bank builder is not a lower bound on writing a cache during the initial computation.

The role names are prompts with common execution capabilities, not reproductions of published model training. Rule gates reuse the real all-case reviewer outputs and are counterfactual cost/coverage summaries. The live syntax collector can omit a SEMI/ANTI right table. The audit's reference scanner includes those and validates against DuckDB. The rescanned gate is an additional diagnostic, not an intervention on the locked model runs. scope6_bounds also checks whether the final relation before a top-level cut strictly contains the actual displayed result. A missing row is a scope witness, not evidence of a wrong decision by itself. scope6_sensitivity is a post-grading interpretation fork for B06 only. It changes no source data or logged answers, and its effect is not an autonomous recovery.
