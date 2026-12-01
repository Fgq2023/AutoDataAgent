# Reliability implementation ledger — 2026-11-12

Baseline: ea3f465, feat/m4-local-web. This ledger distinguishes implementation,
experiment execution, human review and course submission. No merge or course
submission is implied by a passing engineering test.

## Decisions

- Work in the already selected feature checkout; preserve the audited historical
  runs. No main-branch changes, merge or push in this increment.
- Execute the dependency-ready P0–P2 engineering work first. Later phases retain
  their approved dependencies and dates; no fabricated experiments, feedback,
  personal contributions or teammate modules.
- Empty output is rejected by default. A caller may opt in per artifact with
  TaskSpec.allow_empty. Headerless/malformed files remain errors.
- CheckResult carries passed/failed/not_covered/checker_error. Legacy boolean
  records remain readable and explicitly legacy; no new semantic guarantees are
  inferred from them. Not-covered checks do not block structurally valid work.
- A checker error stops recovery: changing analytical parameters cannot repair
  a broken checker. Existing retry and request budgets remain unchanged.
- The independent grader compares frozen CSV answers, exact text group keys,
  ordered column names and finite numeric metrics with declared tolerance.
  Frozen answers are independently recomputed using read-only SQLite. Human
  approval remains pending, even when all automatic checks agree.

## Evidence ledger

| Item | Version / input | Evidence | Status and limit |
|---|---|---|---|
| M1 | Four matching historical source manifests | outputs/independent_eval_{nzn7e2bi,k213ocwn,zq4bkbme,szr8mgac}/results.json | 72 attempts; old scorer 34/36 per condition |
| M3 | Historical source fingerprints and image ID | outputs/m3_acceptance_kl5ki8zq/results.json | Four Docker groups recorded; not a fresh Docker run |
| M4 CSV/SQL/policy | ea3f465 | outputs/m4_live_ltwkf9qu/results.json and run state/trace | Real-model recorded success |
| M4 text IDs | ea3f465 | outputs/m4_live_h7jo5kpy/results.json and run state/trace | Real-model recorded success, 001 != 1 |
| Historical regrade | Current independent grader hash + frozen input hashes | outputs/independent_regrade_ebys8piw/{results.json,report.md} | 72 attempts; no score changes; no model calls |
| Reference audit | Locked SQLite source hashes | outputs/reference_audit_k6roruc8/results.json | 30/30 SQL recomputations match; human sign-off pending |
| Portable evidence | Manifest hashes for every file | docs/evidence/reliability-baseline.zip | M1/M3/latest M4 and regrading; archive is not a new experiment |

## Execution record

- RED: six new tests failed on missing grader, missing check status, date-pair
  preflight and task-specific empty output. Temp-directory permissions were
  resolved by selecting the existing outputs/tmp before the confirming RED run.
- GREEN: initial six tests passed after shared-path changes.
- Added checker-exception and compatibility coverage; targeted ten tests passed.
- One integration failure exposed direct-script versus module import handling;
  the evaluation entrypoint now imports scripts.independent_grader consistently.
- Final full suite: 163 passed; one upstream deprecation warning. Web tests run
  outside the restricted socket sandbox. `git diff --check` passed.

## Missing external inputs

- Course appendices 1–4, absent from the supplied three-page PDF.
- Named team responsibilities and personal contribution review.
- Supervisor feedback and human reference-answer sign-off.
- Eventual teammate module deliveries. The initial live-credential blocker was
  resolved by a user-supplied process-only credential; P3 was executed below.

## Review and final verification

- Independent review found two scorer issues: count metrics must be exact, and
  broken reference files must not count as model false acceptance. Both fixed.
  The count regression was observed failing before the correction; an offline
  end-to-end evaluation test confirms reference errors stop after one attempt
  and contribute zero false accepts.
- Final SQL audit: outputs/reference_audit_0ea7jfbe/results.json, 30/30.
- Final historical regrade: outputs/independent_regrade_a7r2_kts/report.md,
  unchanged 34/36 in each regime; no model calls.
- Offline baseline: outputs/baseline_cyi36s0f/results.json, 6/6.
- Controlled offline repair: outputs/repair_benchmark_jr4dzz6f/results.json,
  all seven feedback-policy expectations met, including the rejected missing
  source case. Not a live-model accuracy estimate.
- Fresh source copy without outputs: outputs/reliability_clean_v4dli18_/outputs/
  baseline_2op14kwt/results.json, 6/6 using the existing Python environment.
  This checks source reproduction, not dependency installation on a new machine.
- One upstream Starlette/httpx deprecation warning remains; no dependency change
  was needed for the verified behaviour.

P0/P1 automatic evidence work and P2 boundary fixes are implemented in the local
checkout. P0 course-input/PR delivery and P1 human sign-off remain open. P3
measurement is completed below; P4 candidate materials are prepared, while formal
course delivery and P5–P11 remain open.
No merge, push or academic submission was performed.

## P3 continuation — actual live evidence

- Prepared eight distinct synthetic workflows with sixteen frozen attempt slots;
  user-confirmed specifications, grader answers kept outside each data root.
- Original matrix: outputs/representative_fxip0geq/batch_88g8bsgc/results.json,
  14/16 correct,16 HTTP requests. Both R2 failures were empty responses after
 4000 reasoning/output tokens. No plans edited to change these outcomes.
- Review corrections: require actual report table section/path; stop on frozen
  integrity errors; reject continuation under a changed manifest. RED regressions
  observed, then GREEN. Corrected regrading retained14/16.
- Excel typed-text regression reproduced001/1 collapsing into1. Shared profiling
  and loading now preserve typed text and genuine numeric cell types.
- Corrected-version diagnostics: outputs/representative_fnr2muan/, R2 only,
 1/2 correct across3 HTTP requests; remaining invalid-dependency failure retained.
- Aggregate request accounting:19 HTTP requests,60,454 returned-response tokens.
  Credential not stored in source, experiment records or archives.
- Full offline suite170 passed; baseline6/6; controlled feedback expectations7/7.
- P3 methodology, analysis pointers and boundaries: p3-representative-evaluation.md.
- Portable evidence: docs/evidence/p3-live-2026-11-12.zip,490 files; per-file
  checksums verified and credential-pattern scan passed before delivery.
- Ruling: keep the original16-case score and subsequent diagnostic score separate
  because the diagnostic runtime and grading version changed; no generalization
  claim or success-rate improvement is inferred from these small synthetic sets.

## P4 candidate preparation

- Drafting plan committed to a visible file before material review:
  docs/midterm/drafting-plan.md. No Git commit or named authorship is implied.
- Candidate report, primary-source literature comparison, unconfirmed contribution
  ledger, demo runbook and Q&A prepared under docs/midterm/.
- Twelve-slide editable PPTX with Chinese notes and source locators exported;
  package/layout/native-chart/workbook/import validation passed. All twelve PNG
  previews visually inspected. Native PowerPoint application opening was not tested.
- Fresh HTTP rehearsal: outputs/m4_rehearsal_uefh_f62/results.json, two rounds,
  all six normal/recovery/process-resume scenarios passed. Explicit Mock; no API.
- Artifact Session runtime was unavailable, so the bundled Artifact Tool local
  file workflow was used. Literal chart values were embedded as an editable
  workbook snapshot; no external workbook or formulas were replaced.
- No source code, task dataset or old model result was changed for P4; no live
  model requests were made. P5 interfaces were inspected, not implemented here.
- Remaining course gates: appendices1–4, personal attribution, human timed oral
  rehearsal, supervisor feedback, actual freeze commit and course submission.
- Material review clarified that historical user_confirmed_spec metadata refers
  to prefilled TaskSpecs simulating confirmation, not human per-task approval.
  Report, related-work synthesis, Q&A and final r2 slides explicitly state that
  interactive human clarification was not evaluated; frozen records stay intact.
- Final deck: docs/midterm/AutoDataAgent-midterm-candidate-r2.pptx; validation
  receipt outputs/midterm-deck-build/validation-r2.json. Prior draft is superseded.
- Delivery archive: docs/evidence/p4-midterm-candidate-2026-11-12-r2.zip.

## Reproduction commands

    python scripts/audit_references.py
    python scripts/regrade_history.py
    python scripts/package_reliability_evidence.py
    python -m pytest
    python scripts/run_baseline.py

The first three commands need the preserved local outputs/independent_v1 and
historical run folders. The archive includes historical absolute source paths;
use the manifests and relative archive members to inspect it on another machine.
Regrading is performed against preserved outputs, not by re-running a model.
