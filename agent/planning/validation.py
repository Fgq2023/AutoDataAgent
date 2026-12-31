"""Structural checks shared by new, resumed and replanned task graphs."""

from __future__ import annotations

from graphlib import CycleError, TopologicalSorter
from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from agent.core.types import TaskGraph
    from agent.tools.base import Tool


def validate_graph(graph: TaskGraph, registry: Mapping[str, Tool]) -> None:
    """Reject ambiguous bindings before execution. Fill omitted tool names in place.

    Each Step needs a single explicit output. For older hand-written plans
    promote args.name to output_name before checking uniqueness. Never rely
    on a tool's implicit default filename.
    """
    ids = graph.ids()
    if not ids:
        raise ValueError("plan has no steps")
    if any(not isinstance(i, str) or not i.strip() for i in ids):
        raise ValueError("step ids must be nonempty strings")
    known = set(ids)
    if len(ids) != len(known):
        raise ValueError("duplicate step ids in plan")

    outputs: dict[str, str] = {}
    filenames: set[str] = set()
    for step in graph.steps:
        prefix = f"step {step.step_id}: "
        if not isinstance(step.tool, str) or step.tool not in registry:
            raise ValueError(prefix + f"unknown tool {step.tool!r}")
        if not isinstance(step.args, dict) or not isinstance(step.depends_on, list):
            raise ValueError(prefix + "expected an args object and a depends_on list")
        if step.output_name == "" and "name" in registry[step.tool].input_contract:
            step.output_name = step.args.get("name", "")
        output = step.output_name
        if not isinstance(output, str) or not output.strip():
            raise ValueError(f"step {step.step_id}: missing output_name")
        # Even on a case-sensitive host, plans must be portable to Windows.
        if output.casefold() in filenames:
            raise ValueError(f"duplicate output name {output!r}")
        outputs[output] = step.step_id
        filenames.add(output.casefold())

    for step in graph.steps:
        prefix = f"step {step.step_id}: "
        if not isinstance(step.verify, list) or any(
            flag not in ("schema", "semantic") for flag in step.verify
        ):
            raise ValueError(prefix + "unknown verification flag")
        for dep in step.depends_on:
            if not isinstance(dep, str) or dep not in known:
                raise ValueError(prefix + f"unknown dependency {dep!r}")

        tool = registry[step.tool]
        columns = step.output_columns
        if not isinstance(columns, list) or any(
            not isinstance(c, str) or not c.strip() for c in columns
        ) or len(columns) != len(set(columns)):
            raise ValueError(prefix + "output_columns must be a list of unique nonempty strings")
        if step.output_columns and tool.output_contract.get("kind") not in ("table", "dataframe"):
            raise ValueError(prefix + "output_columns requires a table-producing tool")
        if "name" in tool.input_contract:
            if "name" in step.args and step.args["name"] != step.output_name:
                raise ValueError(prefix + "args.name must match output_name")
            step.args["name"] = step.output_name
        tool.validate_args(step.args)
        for key in tool.artifact_args:
            if key not in step.args:
                continue
            refs = step.args[key]
            for ref in refs if isinstance(refs, list) else [refs]:
                if not isinstance(ref, str) or ref not in outputs:
                    raise ValueError(prefix + f"references artifact {ref!r} that no step produces")
                if outputs[ref] not in step.depends_on:
                    raise ValueError(
                        prefix + f"references artifact {ref!r} (produced by {outputs[ref]!r}) "
                        "but does not depend on its producer"
                    )

    try:
        TopologicalSorter({s.step_id: s.depends_on for s in graph.steps}).prepare()
    except CycleError as exc:
        raise ValueError("plan contains a dependency cycle") from exc
