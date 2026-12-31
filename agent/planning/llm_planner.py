"""LLM planner (subtopic A, live mode).

Asks an OpenAI-compatible model to decompose the goal into a task graph,
*grounded* in the real data profiles and the real tool catalog, then
validates the model's answer strictly:

  * every tool must exist in the registry
  * step ids unique, dependencies must exist and be acyclic
  * artifact references must be produced by upstream steps

Live planning propagates provider and validation errors. Offline demos select the mock planner explicitly.
"""

from __future__ import annotations

import json
import re
from typing import Any

from agent.core.context import DataContext
from agent.core.types import Step, TaskGraph
from agent.llm.client import LLMClient
from agent.planning.base import BasePlanner
from agent.planning.mock_planner import MockPlanner

_SYSTEM_PROMPT = (
    "You are a task planner for a data-analysis agent. "
    "Decompose the user's analytical goal into a small task graph. "
    "Use confirmed TaskSpec answers and treat document quotes as business evidence. "
    "Use ONLY the tools from the provided catalog and ONLY the provided data "
    "sources. Answer with a single JSON object, no prose, no code fences, in "
    "the exact shape: "
    '{"goal": str, "steps": [{"step_id": str, "description": str, "tool": str, '
    '"args": {}, "depends_on": [str], "verify": ["schema"] or ["schema", '
    '"semantic"], "output_name": str}]}. '
    "When the goal explicitly specifies exact output columns, declare them in order in an optional output_columns array on that table step. "
    "Artifact args (e.g. \"input\") must reference the output_name of steps "
    "listed in depends_on. Set args.name to the same value as output_name when the tool accepts name. "
    "Honor the explicit task_contracts, including their "
    "required artifact names, filters, grouping and metrics. Keep plans minimal: usually 3-6 steps."
)


def _tool_catalog() -> list[dict[str, Any]]:
    from agent.tools.base import REGISTRY

    return [
        {
            "name": t.name,
            "description": t.description,
            "input_contract": t.input_contract,
            "output_contract": t.output_contract,
        }
        for t in REGISTRY.values()
    ]


class LLMPlanner(BasePlanner):
    label = "llm"

    def __init__(self, client: LLMClient | None = None,
                 fallback: MockPlanner | None = None):
        self.client = client or LLMClient()
        self.fallback = fallback or MockPlanner()

    # ------------------------------------------------------------------ #
    def plan(self, goal: str, ctx: DataContext) -> TaskGraph:
        if not self.client.is_live:
            from agent.llm.client import LLMError
            raise LLMError("live planner requires model credentials; select mock mode explicitly")
        graph = self._ask(goal, ctx)
        self._validate(graph)
        return graph

    # ------------------------------------------------------------------ #
    def _ask(self, goal: str, ctx: DataContext) -> TaskGraph:
        user = json.dumps(
            {
                "goal": goal,
                "task_spec": ctx.task_spec,
                "task_contracts": ctx.task_contracts,
                "data_sources": [
                    {"name": p.name, "path": p.path, "kind": p.kind, "schema": p.schema,
                     "issues": p.issues}
                    for p in ctx.profiles
                ],
                "tools": _tool_catalog(),
            },
            ensure_ascii=False,
        )
        raw = self.client.complete(_SYSTEM_PROMPT, user)
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
        data = json.loads(text)
        return TaskGraph(
            goal=data.get("goal") or goal,
            steps=[Step.from_dict(s) for s in data.get("steps", [])],
        )

    # ------------------------------------------------------------------ #
    @staticmethod
    def _validate(graph: TaskGraph) -> None:
        from agent.planning.validation import validate_graph
        from agent.tools.base import REGISTRY

        validate_graph(graph, REGISTRY)
