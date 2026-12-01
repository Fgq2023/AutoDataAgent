# Related work and design implications

Checked2026-11-12 against primary author papers. This is a targeted comparison
of four relevant works, not a systematic review or a claim of exhaustive coverage.
Method descriptions below paraphrase identified sections. AutoDataAgent design
implications are our proposed interpretation, not findings reported by the papers.

| Work and source locator | Mechanism / strength supported by source | Boundary relevant to this project | Proposed use in AutoDataAgent |
|---|---|---|---|
| Yao et al., ReAct (2023 camera-ready), §2 and §3–4, [paper](https://arxiv.org/html/2210.03629v3) | Interleaves reasoning and actions with environmental observations; evaluated on QA and interactive tasks. | Those environments do not establish correctness of this project's table calculations or checkpoint recovery. | Keep tool observations and failure feedback explicit; independently test data outputs and durable state. |
| Shinn et al., Reflexion (2023), §3 and §5, [paper](https://arxiv.org/html/2303.11366v4) | Actor, evaluator and reflection components store linguistic feedback in episodic memory without weight updates. | Authors discuss reliance on useful feedback/self-evaluation and absence of a formal success guarantee. | Treat experience as versioned, reviewed development evidence; keep runtime state separate from cross-task learning and protect heldout feedback. |
| Lei et al., Spider2.0 (2025 revision), §2–4, [paper](https://arxiv.org/html/2411.07763v2) | Enterprise-derived SQL workflows include metadata, dialect and project context beyond short single-query translation. | A small SQLite synthetic suite does not reproduce this task/environment scope. | Report present SQLite scope honestly; expand only through a separate protocol rather than borrowing external benchmark labels. |
| Chen et al., ScienceAgentBench (2025 revision), §2.3 and §3–4, [paper](https://arxiv.org/html/2410.05080v3) | Assesses task-level programs, execution outputs and costs; includes expert validation of task construction. | Its scientific program tasks and validators differ from this prototype's tables/reports. | Separate completion, final correctness and cost; audit references independently; retain human approval and all failures. |

## Synthesis and research gap

These papers motivate observable action/feedback loops, explicit treatment of
memory, and careful task-level evaluation. They do not prove that our recovery
implementation improves reliability. Our bounded question is whether, with the
same model and budgets, verification-driven local recovery can reduce false
acceptance and redundant upstream execution while improving final correctness.
Current parameter repair and persistence establish a prototype; structural local
repair remains future work. A controlled comparison must isolate model, task,
verification access, recovery policy and budgets.

The P3 result14/16 describes synthetic tasks with prefilled TaskSpecs simulating
confirmed requirements; no per-task human confirmation was evaluated. It
is not a comparable score on any paper above. The follow-up1/2 diagnostics used
a changed implementation and cannot establish an improvement effect.

## Citation register

- ReAct: arXiv2210.03629v3, Shunyu Yao et al., 10Mar2023 version.
- Reflexion: arXiv2303.11366v4, Noah Shinn et al., 10Oct2023 version.
- Spider2.0: arXiv2411.07763v2, Fangyu Lei et al., 17Mar2025 version.
- ScienceAgentBench: arXiv2410.05080v3, Ziru Chen et al., 31Mar2025 version.

No external benchmark experiment was executed in preparing this comparison.
