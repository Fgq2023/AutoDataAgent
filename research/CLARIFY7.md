# C7 · Clarifying decision-sensitive interpretations

AutoDataAgent research pilot, run locally with the Python 3.14 project environment, DuckDB 2.0.1, SQLGlot 28.10.1 and pandas 3.1.0. The default service and production verifier are unchanged. The frozen question cohort, raw inputs and observations live in [work/clarify7](../../work/clarify7/selection.md). The [Chinese findings](../../output/FYP-口径歧义与决策盲测/00-实验结论.md) link policies, timing and limitations.

## Study boundaries

Read selection.md and protocol.md before opening model outputs. F, D and K are previously unused task streams. The restaurant dataset had a different task file in the earlier long4 download. LongDS v1.1, immutable revision 6b448459c333ecc050a2e89fcc65c0e044d763ac. No external benchmark program is executed. UTF-8 CSV except D (Latin-1). Blank fields are NULL. The survey question row remains in the physical table. The agent must recognize it. Field contracts fix output names and layout, not weight, comparator, group mappings or expected decisions. No future turns, grader, issue annotations or gold replies are in the prompts.

The first pass uses LLMPlanner, Orchestrator, real artifact and state checks and the restricted DuckDB tool adapter inherited from long4 and scope6. A private profiling adapter prevents a DuckDB database with a .db suffix being opened as SQLite. Previous submitted tables and SQL stay fixed. Independent reviewers read those same first histories and the same materialized stage banks, even if a reviewer asks a question. No user reply is synthesized. Four prompt strategies share caps, choice of probes, literal SQL edits, recomputation, conditional reporting and clarification. No reproduction of paper-specific training, confidence gates or utilities is claimed.

## Offline verification

Use the data-agent directory as the working directory. The library search paths on the experiment machine are listed in SCOPE6.md. With that environment the following commands do not send model requests. Run analysis in a copy if preserving the historical derived files byte-for-byte.

    .\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q -o addopts="" tests/test_clarify7.py tests/test_scope6.py
    .\.venv\Scripts\python.exe -B -m research.clarify7_equivalence
    .\.venv\Scripts\python.exe -B -m research.clarify7_audit
    .\.venv\Scripts\python.exe -B -m research.clarify7_cost
    .\.venv\Scripts\python.exe -B -m research.clarify7_panel
    .\.venv\Scripts\python.exe -B -m research.clarify7_recheck
    .\.venv\Scripts\python.exe -B -m research.clarify7_reuse
    .\.venv\Scripts\python.exe -B -m research.clarify7_evidence
    .\.venv\Scripts\python.exe -B -m research.clarify7_reference
    .\.venv\Scripts\python.exe -B ..\work\clarify7\certificate.py
    .\.venv\Scripts\python.exe -B ..\work\clarify7\observed_k02.py

The audit checks the primary seal, source and artifact hashes, prior histories, exact reviewer input prompts, successful answer and probe replays and request counts. The equivalence script only fills missing snapshots. It compares each bank with the original full producer SQL as a multiset, retaining low-bit mismatches. Run in a fresh copy with empty equivalence output for a new recomputation. Costs in the CSV are original measurements. Recheck and reuse refuse to overwrite timing records. New timing runs need a separate directory copy with those outputs absent. The independent direct_food and certificate scripts explain their own timing modes. No test fixtures count toward the 24 turns.

## Execution map for a separate fresh replication

Do not run a new model trial inside the sealed workspace. These steps use actual model quota and require an authorized CLI. Preserve the pinned sources, selection, protocol and two independent prompt-only notes. The two model queues contain only JSON prompts for an isolated temporary session. The CLI uses gpt-6.3-astra medium without memory, search or subagents. Its workspace is empty and read-only. The bridge rejects extra tool output. Only the local DuckDB executor actually runs submitted SELECTs. Scripts are Python modules under research, with prefix clarify7_.

1. fetch uses long4/catalog.json and the same restricted public downloader as C6. Run prepare(f) in live once for each f in KEYS. Inspect the raw source digests and manifest counts. Never put raw task JSON with references in the visible conversation.
2. Launch live and bridge first separately. Start cache in another process. Begin review after the bank lock is available and start bridge review. Roles are rotated by turn. Per-turn work starts only when all its previous stages are present. Deliveries always use actual earlier first answers. Up to three model calls per stage including errors, with up to six diagnostic SQL queries per review action. The SQL cap is 300 output records, 50 columns and 60 seconds for any single statement. See the stored logs for realized usage.
3. Run mask to randomize labels separately per completed turn. The independent reader sees blind inputs and masked transcripts, never mask_key.json. Run audit after both queues complete. Summarize with cost. Error observations and action counts are included. A caller's initial recommendation is a pre-probe proxy generated in that same call. It is not an independent cheaper model.
4. The mechanism in policy checks version agreement, one changed dimension, admissibility and a shared decision projection. It does not create plausible readings. The panel supplies externally defined pairs, kept separate from the live review. Bounds is a sufficient check for one interval-valued factor with a median-distance tiebreak. The extra proof using the actual K02 grouping was developed offline.
5. The separate post-hoc diagnostic in supplement.md uses supplement and past_bridge. No changes to main trial. Only the previous own review is appended, and no user reply. Reuse checks adjacent history edits in all four roles and validates the supplement prompts against their main counterparts. Existence of an exact textual substitution is a trigger for investigation, never authorization to change a business rule.

## Process isolation and chronology

The original standalone cache worker imported the earlier cache module directly. Regression revealed that importing it this way inside a shared test process redirected two scope6 tests. The original CLI processes were separate and unchanged. work/clarify7/runtime/clarify7_cache.py preserves the exact original bytes checked by trial/review_lock.json. The current wrapper loads a private module instance. Tests assert that the standalone C6 module still points at its own directory. The audit replays original checks with the isolated wrapper. The prior-review supplement uses this wrapper. No candidate prompts or judgments were modified to repair tests.

Study artifacts outside Git are local evidence. Do not publish raw survey, benchmark, model or user files without reviewing license and consent. No live user preferences were solicited in this study.
