# Verification and Local Repair in AutoDataAgent

DSAA 4591 Final Year Project · Research Milestone Report · 29 November 2026

Author: Guangquan FENG

**Summary.** A data agent can produce a plausible table even when its SQL calculates the wrong quantity. AutoDataAgent tests whether checking results against explicit task requirements can detect such errors and guide a repair without repeating useful work. In a controlled comparison on one order database, ordinary checks accepted both an incorrect year and an incorrect aggregation. A source-based check caught both. With the same check and one model repair call per fault, the system recovered the correct monthly results in both cases. A separate evaluation produced correct outputs on 14 of 16 attempts across eight synthetic tasks. The next study will measure how much upstream work local repair saves at a fixed budget and whether it changes final answer correctness on unseen tasks.

## 1. Research question and scope

I built the AutoDataAgent framework for running data-analysis workflows over spreadsheets, SQL tables and written business rules. This report examines how the framework checks answers and recovers from failed steps. Consider a request for monthly sales totals. Both a sum and a mean can yield twelve rows with the expected column names. An execution log can therefore look healthy even when the analyst receives the wrong answer. This project asks whether a data agent can detect an analytical error, correct the affected step and retain results that remain valid. A **false acceptance** occurs when the agent accepts a result that an independent grader judges wrong. **Repeated upstream work** counts additional executions of already completed, unaffected steps.

## 2. What prior work contributes

ReAct uses observations from tools to guide subsequent actions [1]. Reflexion turns feedback from a trial into written reflections that can inform later trials [2]. Both motivate recording what the agent observed before it changed course. In a sales workflow, a database may return rows for any valid year. The observation that SQL executed supplies little evidence about which year the analyst requested. AutoDataAgent therefore tests a source of feedback outside the generated plan: an explicit definition of the intended result.

Two SQL repair approaches sharpen that comparison. Self-Debugging prompts a model to explain and revise a program. On Spider, the benefit of explanation varied across models [3]. DIN-SQL decomposes query generation and prompts a model to check its SQL for mistakes, including aggregation errors [4]. Both make revision possible after a first prediction. AutoDataAgent asks what an independently recomputed value adds to the decision to accept or revise a query, and how much of a multi-step workflow must then run again. The SQL experiment below isolates detection from repair. Direct comparisons with these published systems remain outside the present evidence.

Spider 2.0 exposes the metadata, dialect and project context involved in enterprise SQL [5]. ScienceAgentBench evaluates programs, their outputs and execution costs on expert-reviewed tasks [6]. The first benchmark shows why a small SQLite task offers limited evidence about enterprise use. The second motivates independent output grading and cost accounting. A policy that raises correctness by repeatedly calling the model would have a different practical value from one that achieves the same result within the original budget.

## 3. How the agent framework works

**From a request to a plan.** For a task with explicit requirements, the task specification records the goal, selected sources and applicable business rules. For a regional net sales request, sales.csv contains signed amounts, customers.db maps customers to regions, and policy.md says to include refunds. The framework profiles the sources and gives the model their schemas and the task specification. The model proposes a directed acyclic graph. Each step names a tool, its inputs, its output and its dependencies.

**From plan to execution.** I built the framework that validates this proposal and runs it. It rejects unknown tools, cycles and references to outputs that a step cannot obtain from its declared upstream steps. The scheduler selects a step when its dependencies have succeeded. In the recorded run, the join waited for both reads. Generated Python then summed the signed amounts in Docker. The report used both the resulting table and the chart (Figure 1).

```mermaid
flowchart LR
    A[Read sales] --> C[Join by ID]
    B[Read customers] --> C
    C --> D[Sum by region]
    D --> E[Draw chart]
    D --> F[Write report]
    E --> F
```

**Figure 1. Data dependencies in the recorded regional sales workflow**

**Deciding whether to continue.** After a tool returns, the verifier checks its output structure and any applicable task rule. If no check fails, the framework checkpoints the output and its status. A failed check invalidates that attempt’s output. Within the remaining budget, the recovery policy can retry the step, ask the model to revise permitted parameters, or stop. A revised step must execute and pass the applicable checks before its output can be used.

**What a checkpoint establishes.** In this run the structural checks passed. The trace marked business-rule coverage as not_covered. A separate calculation from the source rows confirmed East = 85 and West = 70. For the SQL experiment in Section 4, an explicit rule brings that kind of independent comparison into the execution loop. The three policies test what changes when the system can detect a mismatch and when it can also act on it.

**Run evidence.** [Six-step execution trace](../../outputs/web-demo-2026-11-22/runs/run_20261123_000801/trace.json) and [independent source check](../../outputs/web-demo-2026-11-22/verified-result.json).

## 4. Controlled SQL experiment

**Task and controls.** On 30 October 2026, deepseek-v4.1-flash generated one plan to compute the order count and total amount for each month of 2024. The experiment replayed that plan against the same SQLite database in nine runs. Within each of three checking policies, one run used the original query, one changed the date filter to 2025, and one replaced SUM(amount) with AVG(amount) while retaining the output column name. Replaying the plan held the initial SQL constant across policies. Each table cell below represents one run.

**Verification and repair.** The first policy applied the existing execution and output-structure checks. The second added a task contract specifying the year, grouping, count and sum. Its checker read the source records and recomputed the values with decimal arithmetic independently of the generated SQL. It compared month keys and exact counts, allowing a 0.005 tolerance for amounts. The third policy used the same checker and gave the model its failure feedback. A proposed repair could change the SQL parameter while retaining the source and expected output. The checker evaluated the new table before the workflow continued.

**Table 1. Final outcome by fault and checking policy**

| Query condition | Existing checks | Contract only | Contract with model repair |
| --- | --- | --- | --- |
| Original 2024 sum | Correct | Correct | Correct (0 repair calls) |
| Year changed to 2025 | Accepted wrong year | Rejected | Correct (1 repair call) |
| Mean substituted for sum | Accepted wrong amount | Rejected | Correct (1 repair call) |

For January 2024, the 32 source orders totalled **37,681.99**. The faulty query returned **1,177.56** when rounded, a credible-looking mean in the total column. The year fault returned a plausible January row too: 22 orders totalling 34,723.98, all from 2025. Recalculation from the original 2024 records confirmed all twelve monthly totals and counts in each repaired output. This comparison shows where the improvement arose: supplying the contract changed the acceptance decision, while adding model repair produced a correct deliverable after rejection. One database and one run per cell leave the frequency of either benefit on new tasks open.

A second controlled test examined five recoverable column-name or parameter faults in a fixed template plan. A real model corrected all five with one repair call each. Substituting an equivalent tool corrected none. Both policies stopped when the input file was missing. The faults directly favoured a method able to edit parameters. A stronger comparison would give both policies the option to edit parameters and vary whether they receive independent verification feedback.

## 5. Progress beyond the controlled experiment

**Reuse after interruption.** The command-line and Web interfaces use the same execution service. After an interruption it restores the saved plan from SQLite and checks file hashes for the inputs and completed outputs. In a separate run interrupted during regional aggregation, both reads and their join were reused. The unfinished aggregation ran again. Cumulative model requests stayed at one. This demonstrates reuse in one case. Estimating its savings requires a paired restart from the same failure. Editing a subgraph and invalidating its affected outputs remains a goal.

**Table 2. Development evidence under different task and input conditions**

| Evaluation | Task and information available | Independently correct |
| --- | --- | --- |
| Bike Sharing, natural language | 12 development tasks, three runs each | 34/36 |
| Bike Sharing, contract-assisted | Same tasks, grading contract supplied | 34/36 |
| Synthetic workflows, frozen version | Eight tasks, prefilled specifications, two runs each | 14/16 |
| Revised version, diagnostic only | Two reruns of the failed Excel–JSON task | 1/2 |

The public Bike Sharing data [7] supply a second setting. The identical totals conceal a useful difference. In the first run of task I003, the natural-language condition marked a table with incorrect columns complete. The contract-assisted condition caught a column mismatch during execution. An independent grader compared the 72 saved outputs with frozen reference answers and reproduced both totals without new model calls. A separate SQLite audit reproduced all 30 prepared reference answers. Human review is pending.

The eight synthetic tasks covered cleaning, table questions, SQL and reports. Both original failures occurred on the same Excel–JSON report task: the planner used its 4,000-token output allowance and returned no executable plan. After changes that included preserving distinct Excel text identifiers, one diagnostic run succeeded and the other named an unknown dependency. The observations do not identify the cause of the original token exhaustion. The frozen matrix used 16 model requests and the two later diagnostics used three. Prefilled requirements simulated confirmation by a user. Interactive clarification received no evaluation in this experiment.

**Coverage.** In the regional sales run (Figure 1), the table matched the source totals, yet the chart tool drew a line where the task requested bars. A grader that checks numbers and file presence misses this error. The engineering baseline passed six scenarios, and the regression suite passed 170 offline tests. Their scope is implementation behaviour. Accuracy on unseen tasks requires a separate evaluation.

## 6. Next study and delivery risks

The planned comparison will use the same tasks, model version, requirement information and resource limits across five policies. The policies are one attempt, fixed retry or tool substitution, local parameter repair, local subgraph repair, and full replanning. Per-run limits are eight model requests, 24 tool attempts and 600 seconds. A first development comparison will pair local repair with a run restarted from the same failed plan. Each pair will use the same independent grader. Natural failures and injected faults will be analysed separately. For each policy, the study will report correct answers and false acceptances per attempted task, repeated upstream steps, actual model and tool calls, and elapsed time. It will retain failures and report the number of distinct tasks as well as repeats.

**Table 3. Work plan and criteria for completion**

| Dates | Deliverable and acceptance criterion |
| --- | --- |
| 16 Dec 2026–3 Jan 2027 | Ground task requirements in source data. Tests must detect wrong years, metrics, refund handling and unsupported numerical claims in reports. |
| 4–31 Jan | Implement local graph edits. On three cases requiring structural changes, check the final answer, unchanged upstream outputs and cumulative budgets. |
| 1 Feb–21 Mar | Test the framework interfaces to the fine-tuned model and the document retriever separately. Freeze the evaluation protocol after validation. |
| 22 Mar–11 Apr | Run the held-out comparison with three repeats per task. Record each attempt, including budget stops, and publish outcomes per policy. |
| 12 Apr–12 May | Reproduce key tables from the frozen records, document limitations and complete the thesis by 12 May. |

**Graph edits may invalidate useful work (medium likelihood).** A wrong dependency decision can preserve a stale result. Test each proposed edit against full recomputation and check hashes of unaffected outputs. If the January checks fail, retain parameter repair for the main comparison and report structural repair as experimental.

**Planner failures may consume the run budget (high likelihood on the difficult report task).** Token exhaustion and invalid dependencies already occurred. Record planning failures separately, enforce identical limits and count transport retries. If quota interrupts a batch, resume the saved sequence under the frozen settings or report the incomplete denominator.

**A reference error can distort the comparison (medium likelihood).** Secure human review of ambiguous requirements before freezing the answers. Keep reference files outside model inputs and reserve held-out tasks for final evaluation. If a task informs a design change, move it to development and document the change. These steps address both grading error and leakage from evaluation into design.

## 7. Individual contribution and disclosure

My early contribution was building the execution framework that connects model-generated plans to data tools. I integrated dependency checks with tool scheduling so that each step runs when its inputs are ready. The framework records verification results and uses checkpoints to resume interrupted work. I am responsible for the individual report and presentation on this framework. One teammate is fine-tuning a model based on Qwen3.8 27B, and the other is developing document retrieval. The framework experiments reported here used deepseek-v4.1-flash.

I checked the archived runs in Table 1 against my own calculation from the 32 January 2024 orders. Their sum was 37,681.99 and their mean was 1,177.5621875. The original checks accepted the mean in the total column. The contract caught the discrepancy. I traced the first SQL execution, an unchanged retry and a third execution with SUM. Only the correction used a model repair call.

In the wrong-year run, the accepted first row was January 2025, with 22 orders totalling 34,723.98. The contract rejected the 2025 month keys despite the twelve-row result. I checked that one repair call shifted the date range from [2025-01-01, 2026-01-01) to [2024-01-01, 2025-01-01). With the original query, all three policies finished with zero repair calls and matched my January calculation.

Codex assisted with code changes, test construction, experiment execution and organising the saved results. With Codex’s help, I located relevant papers and checked descriptions in my literature review against the corresponding papers. Codex also helped me draft and revise the English report, prepare the slides, speaker notes and defence questions, and assemble the worksheet I used for the Table 1 checks described above.

## References

[1] S. Yao et al. (2023). ReAct: Synergizing Reasoning and Acting in Language Models. [arXiv:2210.03629v3](https://arxiv.org/abs/2210.03629v3).

[2] N. Shinn et al. (2023). Reflexion: Language Agents with Verbal Reinforcement Learning. [arXiv:2303.11366v4](https://arxiv.org/abs/2303.11366v4).

[3] X. Chen, M. Lin, N. Schärli and D. Zhou (2023). Teaching Large Language Models to Self-Debug. [arXiv:2304.05128v2](https://arxiv.org/abs/2304.05128v2).

[4] M. Pourreza and D. Rafiei (2023). DIN-SQL: Decomposed In-Context Learning of Text-to-SQL with Self-Correction. [arXiv:2304.11015v3](https://arxiv.org/abs/2304.11015v3).

[5] F. Lei et al. (2025). Spider 2.0: Evaluating Language Models on Real-World Enterprise Text-to-SQL Workflows. [arXiv:2411.07763v2](https://arxiv.org/abs/2411.07763v2).

[6] Z. Chen et al. (2025). ScienceAgentBench: Toward Rigorous Assessment of Language Agents for Data-Driven Scientific Discovery. [arXiv:2410.05080v3](https://arxiv.org/abs/2410.05080v3).

[7] H. Fanaee-T (2013). Bike Sharing [dataset]. UCI Machine Learning Repository. [doi:10.24432/C5W894](https://doi.org/10.24432/C5W894).

**Project records.** In the project repository, Table 1 can be traced to the [nine-run SQL comparison](../../outputs/generic_semantic_vddf0lk1/results.json). Supporting records include the [parameter-fault experiment](../repair-benchmark.md), [Bike Sharing failure log](../m1-dev-baseline-2026-11-03.md), [synthetic evaluation and archived outputs](../p3-representative-evaluation.md), [checkpoint reuse record](../../outputs/m3_live_recheck_1u8g9ncw/results.json) and [project roadmap](../execution-roadmap-2026-11-12.md). The SQL run directory is named generic_semantic_vddf0lk1. Its case and policy folders retain the execution traces and monthly tables, including the original incorrect values.
