# Demonstration runbook and speaker preparation

Guangquan FENG presents the agent framework. The 13 slides are designed for a
ten-minute individual segment. For a joint three-student session, the course
guideline requires at least 30 minutes in total and each student must speak.
Confirm the running order and the time reserved for questions with the supervisor.
The timings below are rehearsal targets.

The full English script and sources are embedded in each slide’s speaker notes.
The timing cues below cover the personal talk. Questions follow the closing.

## Personal rehearsal timing

| Slide | Elapsed time | Duration | Focus |
| --- | --- | --- | --- |
| 1 | 0:00–0:30 | 30 s | Individual scope and research question |
| 2 | 0:30–1:10 | 40 s | Injected SQL fault |
| 3 | 1:10–2:10 | 60 s | Literature and choice of feedback |
| 4 | 2:10–2:35 | 25 s | Nine registered tools by function |
| 5 | 2:35–3:55 | 80 s | Refund confirmation and the six-step regional sales plan |
| 6 | 3:55–5:15 | 80 s | Framework decisions and a conditional model repair |
| 7 | 5:15–5:45 | 30 s | Evaluation design |
| 8 | 5:45–6:05 | 20 s | Functional results |
| 9 | 6:05–6:30 | 25 s | Planning failures |
| 10 | 6:30–7:45 | 75 s | Three-policy controlled SQL comparison |
| 11 | 7:45–8:25 | 40 s | Next controlled study |
| 12 | 8:25–8:55 | 30 s | Limits of the grader |
| 13 | 8:55–10:00 | 65 s | Planned clarification comparison, milestones and fallback |

**Opening in English.** My name is Guangquan FENG. I built the AutoDataAgent framework. One teammate is fine-tuning a Qwen3.8 27B model. The other works on document retrieval. How does a request become a result we can trust? Who turns the request into steps, who checks the answers, and what work can we keep when a step goes wrong? Let’s start with a query that ran successfully.

**Slide 4 walkthrough.** Introduce the nine tools by purpose and point to the six tools used in the recorded task. Move from the catalog to the user’s refund rule.

**Slide 5 walkthrough.** Trace the preset refund question through the confirmed answer and the six-step graph. The model proposes the graph in one call. The framework validates dependencies and executes ready steps. Independent recomputation confirmed East 85 and West 70.

**Slide 6 walkthrough.** Contrast the regional run, which used one planning call, with the separate monthly SQL test. The framework detected the mismatch and chose the recovery action. The model repaired the query parameters in one extra call. The framework reran and checked the result. Distinguish repair from resuming the separate interrupted run.

**Key transition into slide 10.** Return to the January sales example. Walk across the
normal-query row first, then follow each injected fault from acceptance through
rejection to a checked repair. The archived run contains one observation per cell.

**Closing.** Compare direct planning, a fixed refund question and a proposed planner that decides whether to ask. Give each arm the same model, task and budget. Use the same underlying user intent, with at most one question and a consistent reply if asked. Grade final tables and count wrong answers accepted, unnecessary questions on clear tasks and model calls. The existing recovery milestones and January fallback remain on slide 13.

## Automated rehearsal evidence

Executed scripts/rehearse_m4.py on 2026-11-12, producing
outputs/m4_rehearsal_uefh_f62/results.json. Two rounds each passed normal,
controlled-error recovery and actual HTTP-service termination/restart/resume.
The script checks independent numerical answers, previews, PNG/report/ZIP and
upstream reuse. These use explicit Mock and synthetic data. They are different
from the recorded real-model P3 attempts and from a student's oral rehearsal.

## Optional demonstration for questions

1. Start the local Web service with a synthetic demo workspace. Explain that
   the demonstration uses Mock and a trusted local subprocess backend.
2. Normal run: submit the trend goal, show confirmed sources, dependency steps,
   checks, table and figure; download the evidence ZIP. Show any uncovered checks.
3. Controlled failure: select the permanent aggregate injection. Show retry and
   equivalent aggregate_pivot substitution; compare the independently checked
   final answer. Explain this does not prove open-ended structural replanning.
4. Interrupted service: use the automated rehearsal to terminate the real HTTP
   server after upstream checkpoints, restart and resume. Show the unchanged
   upstream attempt counts and continued budgets in the trace.
5. If live provider/Docker is unavailable, use preserved P3 snapshots and traces.
   Label them recorded real-model evidence; do not present replay as a new run.

## Likely questions and evidence-grounded answers

**What is already autonomous?** With explicit requirements, a model generates a
validated DAG and tools execute without per-step approval. General business
ambiguity detection and goal-to-spec inference are still limited.

**How should I interpret 14/16?** This covers 16 attempts on eight synthetic tasks
with prefilled TaskSpecs simulating confirmation. Repeats share tasks; generalization and broad
real-world capability are not established.

**Did the correction improve performance?** Only 1/2 follow-up R2 diagnostics
passed under a changed version. That subset is not comparable to the full
original matrix and does not establish a causal effect.

**What failed?** Both initial R2 calls returned empty content at the output cap.
The later failure was an invalid dependency after a transport retry. Typed Excel
ID loss was independently reproduced and corrected, but not proven to cause the
original empty responses.

**What does verification prove?** The named checks only. Schema, task contracts
and independent final-table scoring have different coverage. Prose and plot
meaning remain unverified; skipped checks are not displayed as passes.

**Why separate a scorer?** Reusing runtime verification for final grading can
reproduce the same bug. The new scorer uses frozen CSV answers, with independent
SQLite recomputation and pending human reference approval.

**Is Docker a complete system security boundary?** Generated Python uses Docker.
File loading, SQL and other controlled builtins execute on the host. Limits and
source allowlists are tested; this does not prove arbitrary-host-code security.

**Who defines the contract?** The controlled SQL experiment used an explicit
task requirement specifying the year, grouping and metric. The checker recomputed
the answer from source records. General extraction of such requirements remains
under development.

**If the checker can recompute the total, why use an agent?** A deterministic
calculation suffices for this isolated sum. In a broader workflow, the agent
plans and executes multiple steps. The contract checks selected outputs where
an independent rule is available. The SQL experiment tests that boundary.

**What does reusing three steps establish?** The checkpoint run shows that three
specific upstream results were reused after an interruption. Measuring average
savings needs a paired comparison with a full restart at the same failure.

**What is the research contribution?** A proposed controlled study of verified
local recovery, durable artifacts and selective reuse under fixed budgets. The
current prototype and measurements enable that study; they do not yet prove
novelty or a recovery benefit.

**What is your personal contribution?** I built the agent framework and am
responsible for this report and presentation. The framework connects planning,
tool execution, verification and recovery. For example, a query can return the
expected columns and still compute a mean when the task asks for a sum.
The recorded SQL comparison shows how a check against the source rows detects
that error and gives the repair step feedback.

**Which model produced the reported results?** The recorded real-model framework
experiments used deepseek-v4.1-flash. One teammate is fine-tuning a model based
on Qwen3.8 27B. The other teammate develops document retrieval. The work plan
tests their interfaces separately so the framework comparison can hold the
model and requirement information fixed.

**What remains before submission?** Identify the experiment you personally
designed, ran or checked, and confirm the scope of AI assistance. Rehearse your
spoken segment, record any supervisor feedback and select the demonstration
version before the 15 December milestone deadline.
