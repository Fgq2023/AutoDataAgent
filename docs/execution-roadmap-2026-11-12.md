# Approved execution roadmap

Research question: with the same model and budgets, does verification-driven
local recovery reduce false acceptance and redundant upstream work while
improving final task completion?

This is the current roadmap. Historical dated milestone documents retain their
original observations. Technical project objectives are distinct from course
ILOs: the latter also require literature critique, real/noisy data work,
attributable individual contributions and communication.

| Task / dates | Goal | Dependencies | Deliverables | Verification | Risk / status |
|---|---|---|---|---|---|
| P0 Nov 12–15 | Reconcile evidence and version | Audited baseline; course appendices | Ledger, archive, current docs, PR7 readiness | Hashes and clean reproduction | Engineering in progress; rubrics and human records missing; PR7 not merged by this work |
| P1 Nov 16–22 | Independent scoring | P0, preserved answers/runs | Frozen-answer grader, SQL audit, historical regrade, failure classes | Corrupted-answer tests and all72 regraded | Implemented automatic portions; human sign-off pending |
| P2 Nov 23–29 | Honest verification and boundaries | P1 | Four statuses, empty policy, paired date args, shared reporting | Regressions plus full offline suite | Implemented initial boundaries; compatibility verified in tests |
| P3 Nov30–Dec6 | Current autonomous-task evidence | P1/P2, live service | Eight distinct workflows, two per category, two repeats each | Independent scoring, all failures retained, no hand-edited plans | Measurement completed Nov12:14/16; separate corrected-version R2 diagnostics1/2; remaining planner failures retained; see p3-representative-evaluation.md |
| P4 through Dec15 | Midterm research delivery | P0–P3, appendices | Report, slides, literature comparison, contribution log, three demos | Two rehearsals; freeze Dec12; deliver Dec15 | Candidate report,12-slide PPTX with notes, literature comparison and fresh two-round HTTP rehearsal prepared Nov12; named attribution, human oral rehearsal, appendices and supervisor approval pending; see midterm/ |
| P5 Dec16–Jan3 | Grounded requirements/report claims | P2/P3, feedback | Goal-to-TaskSpec draft/clarification, executable bounded requirements, numerical evidence links | Wrong year/metric/refund/report-value tests | Pending; ambiguous semantics need confirmation |
| P6 Jan4–31 | Local subgraph recovery | P5, durable state | Transactional revisions, affected downstream invalidation, three structural-repair cases | Final answer plus unchanged upstream and budgets | Pending; semantic changes require confirmation; retain stable parameter path if experimental |
| P7 Feb1–Mar7 | Team and approved experience integration | P5/P6, modules | Model adapter, versioned semantic retrieval, approved dev experience | Independent switches, module failure, provenance, no test leakage | Pending; API/static replacements keep framework independent |
| P8 Mar8–21 | Freeze experiment protocol | P1/P5/P6, available P7 | Five recovery conditions, fixed model/budgets, separate natural/injected regimes | Validation-only selection, frozen manifests and denominators | Pending; contract-assisted diagnostics remain dev-only |
| P9 Mar22–Apr11 | Heldout evaluation and ablations | P8, independent scorer, Docker | Per-task correctness/false acceptance/recovery/reexecution/overhead/usage/time | Three repeats, all attempts, isolation checks, no tuning on test | Pending; quota stops preserved; contaminated test becomes development evidence |
| P10 Apr12–May12 | Thesis and reproducibility | P9, rubric/feedback | Thesis, all results/limits, contribution statement, installable archive | Clean reproduction; freeze May5; rehearsals May6–11; submit May12 | Pending; result-affecting fixes require new version/re-evaluation |
| P11 May13–30 | Defence and revision | P10, feedback | Slides/Q&A/demo, response log, revised thesis | Defence May17–19; feedback May24; final revision May30 | Pending; prepare offline evidence before defence |

P3 preserves seven distinct existing functional workflows and adds an
Excel/JSON report workflow in place of duplicate counting of the cross-source
workflow. These remain functional evidence. The existing dev/validation/test
domain split is unchanged; no heldout model calls are made during development.

Framework comparisons: one-shot, fixed retry/tool substitution, parameter
repair, local subgraph repair, full replanning. Natural failures and injected
faults, NL-only and user-confirmed specifications, and module ablations are
reported separately. Accuracy is measured, never promised in advance.

Budgets remain three attempts/step, three replans/run, eight model requests/run,
24 tool attempts/run, 600 seconds/run, and 24 actual model requests/batch.
Resume continues consumption. No silent backend/model fallback or automatic
purchase of additional quota.

Course milestones (supplied syllabus): Dec15 presentation10% and report20%;
May12 thesis25%; May17–19 defence45%; May30 revised final thesis. The missing
appendices must be obtained before claiming format/rubric compliance.
