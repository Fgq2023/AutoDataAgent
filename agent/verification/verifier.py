"""The verifier (subtopic C) — two-layer output checking.

Layer 1 (*schema*): every output artifact is what its tool contract
promised — file exists, right kind, loads back with the recorded shape.

Layer 2 (*semantic*): the tool's declared sanity rules run against the
output *and its inputs* (e.g. "cleaning cannot add rows").

Schema runs first; if it fails, semantic checks are skipped — untrustworthy
files cannot be semantically judged.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from agent.core.types import CheckResult, Step, StepResult, Verdict
from agent.verification.schema import check_artifact
from agent.verification.semantic import run_rules

if TYPE_CHECKING:  # pragma: no cover
    from agent.state.manager import StateManager


class Verifier:
    def __init__(self, registry, task_contracts=None, allow_empty=None):
        self.registry = registry
        self.task_contracts = task_contracts or []
        self.allow_empty = set(allow_empty or [])

    def verify(self, step: Step, result: StepResult,
               state: "StateManager") -> Verdict:
        try:
            return self._verify(step, result, state)
        except Exception as exc:
            return Verdict(False, [CheckResult('verification:exception', False,
                                               f'{type(exc).__name__}: {exc}', 'checker_error')])

    def _verify(self, step, result, state):
        try:
            tool = self.registry[step.tool]
        except KeyError:
            return Verdict(
                False,
                [CheckResult(f"schema:{step.step_id}", False,
                             f"unknown tool {step.tool!r}")],
            )

        checks: list[CheckResult] = []
        if not set(step.verify) <= {"schema", "semantic"}:
            return Verdict(False, [CheckResult("verification:flags", False, "unknown verification flag")])
        if not result.outputs:
            return Verdict(False, [CheckResult("schema:outputs", False, "tool produced no outputs")])

        # ---- layer 1: schema -------------------------------------------------
        if step.output_columns and not result.outputs:
            checks.append(CheckResult(f"schema:{step.step_id}", False, "expected a table output"))
        expected_kind = tool.output_contract.get("kind")
        for aid in result.outputs:
            try:
                art = state.artifact(aid)
            except KeyError as exc:
                checks.append(
                    CheckResult(f"schema:{aid}", False, str(exc))
                )
                continue
            checks.append(check_artifact(art, state.run_dir, expected_kind, step.output_columns,
                                         allow_empty=art.name in self.allow_empty))

        if any(not c.passed for c in checks):
            return Verdict(False, checks)

        # ---- layer 2: semantic -------------------------------------------------
        if "semantic" in step.verify:
            inputs = self._resolved_inputs(step, tool, state)
            input_ids = [item.artifact_id for item in inputs]
            for aid in result.outputs:
                # A newly valid retry version may have replaced an input since
                # execution. Never judge the old output against a different table.
                record = state.store.provenance(aid)
                if (record is None or record.step_id != step.step_id or record.tool != step.tool
                        or record.input_artifact_ids != input_ids):
                    return Verdict(False, checks + [CheckResult(
                        f"verification:binding:{aid}", False,
                        "Output provenance differs from the step and input versions being checked",
                        "checker_error",
                    )])
                art = state.artifact(aid)
                rules = [rule for rule in tool.semantic_rules
                         if not (art.name in self.allow_empty and rule['name'] == 'row_count_positive')]
                if step.tool == "join":
                    rules = [dict(rule, params={k: step.args[k] for k in
                             ("on", "how", "cardinality", "require_left_match") if k in step.args})
                             if rule["name"] == "join_key_counts" else rule for rule in rules]
                checks.extend(run_rules(rules, art, inputs, state.run_dir))
                if not rules:
                    checks.append(CheckResult('semantic:coverage', False,
                                              'No applicable tool semantic rules', 'not_covered'))
        else:
            checks.append(CheckResult('semantic:coverage', False,
                                      'Semantic verification not requested', 'not_covered'))

        from agent.verification.task import check_contract
        for contract in self.task_contracts:
            if step.output_name == contract["artifact"] and not any(
                state.artifact(aid).name == contract["artifact"] for aid in result.outputs
            ):
                checks.append(CheckResult("task:missing_output", False, "required task artifact was not produced"))
        for aid in result.outputs:
            art = state.artifact(aid)
            for contract in self.task_contracts:
                if contract["artifact"] == art.name:
                    checks.append(check_contract(contract, art, state.run_dir))
        return Verdict(not any(c.status in ('failed', 'checker_error') for c in checks), checks)

    # ------------------------------------------------------------------ #
    def _resolved_inputs(self, step: Step, tool, state: "StateManager") -> list[Any]:
        inputs = []
        for key in tool.artifact_args:
            value = step.args.get(key)
            if value is None:
                continue
            if isinstance(value, list):
                inputs.extend(state.validate_input(v, step) for v in value)
            else:
                inputs.append(state.validate_input(value, step))
        return inputs
