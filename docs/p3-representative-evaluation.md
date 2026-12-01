# P3 representative live evaluation

Portable evidence: [P3 archive](evidence/p3-live-2026-11-12.zip),490 files with
verified per-file SHA256 values. Includes both suites, original and corrected
analysis, raw model records, run state/artifacts and matching source snapshots.
The archive scan found no OpenCode/API credential patterns.

## Recorded results — 2026-11-12

The initial frozen matrix completed all16 planned attempts with14 correct,
zero observed false accepts, and16 actual HTTP requests. Both R2 repeats failed
before execution: the provider reported finish_reason=length, all4000 output
tokens used as reasoning, and an empty response body. The other seven cases
passed both repeats. These observations do not establish a causal reason for
the model's long reasoning.

Original evidence: outputs/representative_fxip0geq/batch_88g8bsgc/results.json.
Corrected independent regrading: outputs/representative_fxip0geq/
analysis_rlif2bt7/{results.json,report.md}. The stricter report-table check did
not change the14/16 result. Initial scores were not overwritten.

An independent review identified three evaluator issues: mere goal mentions
could satisfy report inclusion; corrupted frozen files were not classified as
evaluation errors; continuation could accept a new manifest. Regression tests
reproduced them before correction. Report inclusion now requires the actual
table section and CSV path; integrity failures stop evaluation without counting
as model false accepts; continuation requires the same manifest digest.

A separate regression exposed Excel type inference collapsing TEXT001 and1
into numeric1. Profiling and loading now preserve typed Excel text while
inferring genuine numeric cells. This was reproduced independently and is not
asserted to be the cause of the initial token-limit failures.

Two further R2 development diagnostics on the corrected version are recorded
separately under outputs/representative_fnr2muan/. One passed; the other failed
plan validation on an unknown dependency after one transport retry. Total:
1/2 correct,3 HTTP requests. Analysis: analysis_sgbh30d0/{results.json,report.md}.
The failed plan was not edited or retried until success. This diagnostic subset
is not a new16-case matrix and must not be combined into an improved benchmark
score. Remaining work includes planning consistency and output-limit handling.

Across initial matrix and diagnostics:19 HTTP requests and60,454 provider-reported
tokens from successful HTTP responses. Failed transport has no token usage
record. Returned model IDs were deepseek-v4.1-flash. Exact source snapshots,
suite/grader hashes, raw responses, execution traces and artifact hashes are
preserved. No heldout-suite model evaluation was performed.

Verification:170 offline tests passed after these changes; six offline baseline
scenarios passed at outputs/baseline_5b067q81/results.json; the controlled offline
repair benchmark met all seven feedback expectations at
outputs/repair_benchmark_qopzo9lo/results.json. One upstream deprecation warning
remains. The credential was supplied through process environment only.

## Protocol

Terminology clarification: the preserved metadata label user_confirmed_spec
means explicit prefilled TaskSpecs simulating confirmed requirements. Fixture
questions/answers were supplied automatically, not confirmed by a human per
task. The model experiment did not evaluate interactive human clarification.

This suite measures eight distinct synthetic functional workflows, two per
category, each repeated twice. The regime is **user-confirmed specifications**,
not NL-only and not grader-contract-assisted. The source fixtures are small,
explicit synthetic equivalents of seven prior workflow designs, plus a new
Excel/JSON report workflow. Results cannot establish heldout generalization.

| ID | Category | Required behaviour |
|---|---|---|
| C1 | Cleaning | Remove exact duplicates, missing rows, explicitly invalid negative amounts |
| C2 | Cleaning | Reject malformed dates, deduplicate, preserve signed refunds |
| Q1 | Table QA | Filter JSON, count records and sum amounts |
| Q2 | Table QA | CSV/SQLite many-to-one join, full matching, signed totals and policy citation |
| S1 | SQL | Customer count and sum within the 2024 date boundary |
| S2 | SQL | Joined city totals within the 2025 date boundary |
| R1 | Report | Monthly signed totals, YYYY-MM, linked PNG and result table |
| R2 | Report | Excel/JSON join, distinct TEXT IDs 001/1, signed totals, Docker Python and policy citation |

## Reproduction

Set OPENAI_API_KEY, OPENAI_BASE_URL and OPENAI_MODEL in the process environment.
For the existing subscription use base URL
`https://opencode.ai/inference/go/openai/v1` and model `deepseek-v4.1-flash`.
The key is never written by these scripts. Build/inspect the existing
`autodataagent-sandbox:local` Docker image before live execution.

    python scripts/run_representative_suite.py --prepare-only
    python scripts/run_representative_suite.py --suite outputs/representative_<id>

Preparation freezes source files and grader-only CSV answers under separate
directories, records their SHA256 values, and creates sixteen planned attempt
slots. The planner receives TaskSpec and only the selected source directory;
it receives no reference answer, grader specification or synthetic reference plan.
Generated Python executes in Docker; controlled host tools retain their existing
boundaries. Raw prompts/responses, plans, trace.json, state.db and registered
artifacts are preserved. The original dev/validation/test suite is untouched.

Each process permits at most24 actual HTTP requests, including transport retries
and repairs. Each run retains the existing eight-request, 24-tool-attempt,
three-attempt/step, three-replan, 600-second limits. No mock fallback or model
switching. Authentication/quota/rate-limit errors stop the batch. Continue a
budget-stopped batch with its saved `next_offset` via `--offset`; existing
attempt slots are rejected rather than overwritten. All failures remain evidence.

## Scoring boundary

Final tables are scored against frozen CSV answers using the independent grader:
exact text group keys, exact count metrics, finite numeric metrics with declared
tolerance, exact columns, no duplicate groups. A report must exist and reference
the answer artifact. Required figures must be PNG files linked in the report;
policy tasks require the policy.md:2 citation. The procedure does not score
explanatory prose, plot semantics or the accuracy of narrative cleaning counts.
Artifact hashes and frozen source hashes provide integrity checks.

Synthetic answers have automated regression checks. Human reference approval,
supervisor feedback and course-format compliance are separate pending actions.
The experiment report must retain failures, actual provider model identifiers,
request/token/time records and the exact source/grader version. Changes made
after examining these results belong to a new development version; do not edit
the frozen inputs or initial plans of this experiment to improve the score.
