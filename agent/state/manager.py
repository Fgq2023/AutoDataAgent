"""The state manager (subtopic B) — one instance per run.

Owns the run directory and its SQLite store, and is the single source of
truth for:

  * step progress (mark / checkpoint / rollback)
  * artifact registration and lookup (with versioned ids on re-runs)
  * provenance records
  * recovery decisions (policy table from :mod:`agent.state.recovery`)
  * the append-only event trace exported as ``trace.json``
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from functools import wraps
from graphlib import TopologicalSorter
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping

from agent.core.types import (
    Artifact,
    ProvenanceRecord,
    RecoveryAction,
    Step,
    StepStatus,
    TaskGraph,
    Verdict,
)
from agent.state.provenance import render_lineage
from agent.state.recovery import decide_recovery
from agent.state.store import RunStore, utcnow

if TYPE_CHECKING:  # pragma: no cover
    from agent.tools.base import ArtifactSpec, Tool


_COMPLETE = (StepStatus.SUCCEEDED, StepStatus.RECOVERED)


def typed_identity(kind: str, meta: dict[str, Any]) -> str:
    """Identity of the bytes and their interpretation, independent of lineage."""
    data = {"kind": kind, "sha256": meta["sha256"]}
    if kind in ("table", "dataframe"):
        from agent.tools.table_codec import TABLE_READER_VERSION
        data.update(reader=TABLE_READER_VERSION)
        for key in ("columns", "string_columns", "null_cells", "n_rows"):
            data[key] = meta.get(key)
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _artifact_evidence(art: Artifact) -> dict[str, str]:
    return {"artifact_id": art.artifact_id, "kind": art.kind, "path": art.path,
            "sha256": art.meta["sha256"], "typed_identity": art.meta["typed_identity"]}


def atomic(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self.store.transaction():
            return method(self, *args, **kwargs)
    return wrapped


class StateManager:
    def __init__(self, run_dir: str | Path, store: RunStore, run_id: str,
                 goal: str, graph: TaskGraph):
        self.run_dir = Path(run_dir)
        self.store = store
        self.run_id = run_id
        self.goal = goal
        self.graph = graph
        self.current_attempt_id: int | None = None

    # ------------------------------------------------------------------ #
    # Construction
    # ------------------------------------------------------------------ #
    @classmethod
    def new_run(cls, outputs_root: str | Path, goal: str,
                graph: TaskGraph) -> "StateManager":
        """Create the run directory, state DB and initial pending rows."""
        root = Path(outputs_root)
        root.mkdir(parents=True, exist_ok=True)

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_id = f"run_{stamp}"
        n = 1
        # Atomically reserve the run before SQLite opens. Two concurrent arms
        # can otherwise both pass exists() and write to the same run.
        while True:
            run_dir = root / run_id
            try:
                run_dir.mkdir()
                break
            except FileExistsError:
                n += 1
                run_id = f"run_{stamp}_{n}"
        (run_dir / "artifacts").mkdir()

        store = RunStore(run_dir / "state.db")
        store.insert_run(run_id, goal)
        store.insert_steps(graph.steps)
        return cls(run_dir, store, run_id, goal, graph)

    # ------------------------------------------------------------------ #
    # Trace
    # ------------------------------------------------------------------ #
    def trace(self, event: str, payload: dict[str, Any] | None = None) -> None:
        if self.current_attempt_id is not None:
            payload = dict(payload or {})
            payload.setdefault("attempt_id", self.current_attempt_id)
        self.store.append_trace(event, payload)

    def export_trace(self) -> Path:
        path = self.run_dir / "trace.json"
        path.write_text(
            json.dumps(self.store.all_trace(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return path

    # ------------------------------------------------------------------ #
    # Step progress
    # ------------------------------------------------------------------ #
    def mark(self, step_id: str, status: StepStatus, error: str | None = None,
             attempts: int | None = None, duration_ms: int | None = None) -> None:
        self.store.update_step(step_id, status, attempts=attempts,
                               error=error, duration_ms=duration_ms,
                               tool=self.graph.get(step_id).tool)

    @atomic
    def checkpoint(self, step: Step, result, verdict: Verdict,
                   final_status: StepStatus) -> None:
        """Finalise a successful step attempt: status + verdict into the store."""
        self.store.update_step(
            step.step_id,
            final_status,
            attempts=result.attempts,
            error=None,
            duration_ms=result.duration_ms,
            tool=step.tool,
        )
        self.trace(
            "step_succeeded" if final_status == StepStatus.SUCCEEDED else "step_recovered",
            {
                "step_id": step.step_id,
                "tool": step.tool,
                "attempts": result.attempts,
                "outputs": result.outputs,
                "verdict": verdict.to_dict(),
            },
        )

    def _descendants(self, step_id: str) -> list[str]:
        """Use both scheduling dependencies and the actual versions consumed."""
        self.graph.get(step_id)
        parents = {s.step_id: set(s.depends_on) for s in self.graph.steps}
        records = {p.artifact_id: p for p in self.store.all_provenance()}
        for art in self.store.all_artifacts():
            record = records[art.artifact_id]
            parents[record.step_id].update(records[i].step_id for i in record.input_artifact_ids)
        affected = {step_id}
        result = []
        for sid in TopologicalSorter(parents).static_order():
            if parents[sid] & affected:
                affected.add(sid)
                result.append(sid)
        return result

    def _invalidate(self, steps: list[str], *, keep_running: bool = False) -> list[str]:
        invalidated: list[str] = []
        for sid in steps:
            for art in self.store.artifacts_of_step(sid, valid_only=True):
                self.store.invalidate_artifact(art.artifact_id)
                invalidated.append(art.artifact_id)
            if keep_running and sid == steps[0]:
                continue
            # Attempt totals are cumulative across revisions, including manual resets.
            self.store.update_step(sid, StepStatus.PENDING, duration_ms=0)
            self.store.after_commit(lambda sid=sid: self.graph.mark(sid, StepStatus.PENDING))
        return invalidated

    @atomic
    def rollback(self, to_step_id: str) -> list[str]:
        """Keep this checkpoint and unrelated branches, reset all its dependants."""
        affected = self._descendants(to_step_id)
        self._invalidate(affected)
        self.trace("rollback", {"to_step": to_step_id, "affected_steps": affected})
        return affected

    # ------------------------------------------------------------------ #
    # Artifacts & provenance
    # ------------------------------------------------------------------ #
    @atomic
    def register_artifacts(self, step: Step, specs: "list[ArtifactSpec]",
                           input_artifact_ids: list[str]) -> list[Artifact]:
        """Persist freshly produced artifacts + provenance records.

        Ids are versioned: a name registered twice gets ``_v2``, ``_v3``...
        so re-executed steps never shadow audit history.
        """
        arts: list[Artifact] = []
        for spec in specs:
            name = spec.name
            n_prior = len(self.store.artifacts_named(name, valid_only=False))
            artifact_id = name if n_prior == 0 else f"{name}_v{n_prior + 1}"
            # A separate logical name may itself end with a version-like suffix.
            while self.store.artifact(artifact_id) is not None:
                n_prior += 1
                artifact_id = f"{name}_v{n_prior + 1}"
            root = self.run_dir.resolve()
            produced = (root / spec.path).resolve()
            produced.relative_to(root)  # refuse outputs outside this run
            content = produced.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            # Reports remain at run-root so their relative artifact links work.
            snapshot = (root / f"report_{digest}.md" if spec.kind == "text"
                        else root / "artifacts" / "_versions" / (digest + produced.suffix))
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            if not snapshot.exists():
                snapshot.write_bytes(content)
            elif snapshot.read_bytes() != content:
                raise ValueError(f"artifact changed: {name}")
            meta = {**spec.meta, "sha256": digest, "producer_path": spec.path}
            meta["typed_identity"] = typed_identity(spec.kind, meta)
            art = Artifact(
                artifact_id=artifact_id,
                name=name,
                kind=spec.kind,
                path=snapshot.relative_to(root).as_posix(),
                meta=meta,
                valid=True,
                created_at=utcnow(),
            )
            self.store.insert_artifact(art)
            self.store.insert_provenance(
                ProvenanceRecord(
                    artifact_id=artifact_id,
                    step_id=step.step_id,
                    tool=step.tool,
                    input_artifact_ids=list(input_artifact_ids),
                    created_at=art.created_at,
                )
            )
            arts.append(art)
        self.trace(
            "artifacts_registered",
            {
                "step_id": step.step_id,
                "tool": step.tool,
                "artifacts": [_artifact_evidence(a) for a in arts],
                "inputs": input_artifact_ids,
            },
        )
        return arts

    @atomic
    def invalidate_step_artifacts(self, step_id: str) -> list[str]:
        """Retire this version and all dependants, preserving any active retry."""
        states = {row["step_id"]: StepStatus(row["status"]) for row in self.store.step_rows()}
        steps = [step_id, *self._descendants(step_id)]
        invalidated = self._invalidate(steps, keep_running=states[step_id] == StepStatus.RUNNING)
        if invalidated:
            self.trace("artifact_invalidated",
                       {"step_id": step_id, "affected_steps": steps, "artifacts": invalidated})
        return invalidated

    def lookup(self, name: str) -> Artifact:
        """Latest *valid* artifact registered under *name*."""
        found = self.store.artifacts_named(name, valid_only=True)
        if found:
            return found[-1]
        valid_names = sorted({a.name for a in self.store.all_artifacts(valid_only=True)})
        raise KeyError(
            f"no valid artifact named {name!r}; valid names: {valid_names}"
        )

    def _validate_snapshot(self, art: Artifact) -> None:
        root = self.run_dir.resolve()
        path = (root / art.path).resolve()
        path.relative_to(root)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != art.meta.get("sha256"):
            raise ValueError(f"artifact changed: {art.name}")
        if "typed_identity" not in art.meta:
            raise ValueError(f"legacy artifact {art.name} lacks typed_identity; view/export only")
        if typed_identity(art.kind, art.meta) != art.meta["typed_identity"]:
            raise ValueError(f"artifact interpretation changed: {art.name}")

    def _binding(self, name: str, rows: dict, consumer: Step | None = None) -> Artifact:
        versions = self.store.artifacts_named(name, valid_only=False)
        if not versions or not versions[-1].valid or any(a.valid for a in versions[:-1]):
            raise ValueError(f"expected one valid latest version of {name!r}")
        art = versions[-1]
        record = self.store.provenance(art.artifact_id)
        if record is None or record.step_id not in rows:
            raise ValueError(f"missing producer for {name!r}")
        producer = self.graph.get(record.step_id)
        row = rows[record.step_id]
        alias = producer.output_name or producer.args.get("name")
        if (row["status"] not in _COMPLETE or producer.tool != record.tool
                or row["tool"] != record.tool or (alias and alias != name)):
            raise ValueError(f"invalid producer for {name!r}")
        if consumer is not None and record.step_id not in consumer.depends_on:
            raise ValueError(f"undeclared producer {record.step_id!r} for {consumer.step_id!r}")
        return art

    def validate_input(self, name: str, consumer: Step) -> Artifact:
        """Bind an input at execution time to the producer's current checkpoint."""
        rows = {r["step_id"]: r for r in self.store.step_rows()}
        art = self._binding(name, rows, consumer)
        self._validate_snapshot(art)
        return art

    def validate_checkpoints(self, registry: Mapping[str, Tool]) -> None:
        """Check the persisted successful subgraph before reusing or publishing it.

        The in-memory graph has no restored statuses during resume. An interrupted
        attempt can leave tentative outputs, which the resume path will retire.
        """
        rows = {r["step_id"]: r for r in self.store.step_rows()}
        if set(rows) != set(self.graph.ids()):
            raise ValueError("stored steps differ from the plan")
        # Compare the latest registration and checkpoint to the live rows. A
        # swapped path plus its matching metadata passes both hashes in isolation.
        registered, completed = {}, {}
        for event in self.store.all_trace():
            payload = event["payload"]
            if event["event"] == "artifacts_registered":
                registered[payload["step_id"]] = payload
            elif event["event"] in ("step_succeeded", "step_recovered"):
                completed[payload["step_id"]] = payload
        records = {p.artifact_id: p for p in self.store.all_provenance()}
        outputs: dict[str, list[Artifact]] = {sid: [] for sid in rows}
        for art in self.store.all_artifacts():
            record = records.get(art.artifact_id)
            if record is None or record.step_id not in rows:
                raise ValueError(f"missing producer for {art.name!r}")
            outputs[record.step_id].append(art)
        for step in self.graph.steps:
            sid = step.step_id
            if rows[sid]["status"] not in _COMPLETE:
                continue
            if any(rows[dep]["status"] not in _COMPLETE for dep in step.depends_on):
                raise ValueError(f"incomplete dependency of {sid!r}")
            if len(outputs[sid]) != 1:
                raise ValueError(f"expected one valid output of completed step {sid!r}")
            art = self._binding(outputs[sid][0].name, rows)
            tool = registry[step.tool]
            kind = tool.output_contract.get("kind")
            if kind and kind != art.kind:
                raise ValueError(f"incorrect output kind for {sid!r}")
            self._validate_snapshot(art)
            expected = []
            for key in tool.artifact_args:
                refs = step.args.get(key, [])
                for ref in refs if isinstance(refs, list) else [refs]:
                    expected.append(self._binding(ref, rows, step).artifact_id)
            if records[art.artifact_id].input_artifact_ids != expected:
                raise ValueError(f"input versions differ from current dependencies for {sid!r}")
            registration, checkpoint = registered.get(sid, {}), completed.get(sid, {})
            if (registration.get("artifacts") != [_artifact_evidence(art)]
                    or registration.get("inputs") != expected
                    or registration.get("tool") != step.tool
                    or checkpoint.get("outputs") != [art.artifact_id]
                    or checkpoint.get("tool") != step.tool
                    or checkpoint.get("verdict", {}).get("ok") is not True):
                raise ValueError(f"checkpoint evidence mismatch for {sid!r}")

    def artifact(self, artifact_id: str) -> Artifact:
        art = self.store.artifact(artifact_id)
        if art is None:
            raise KeyError(f"unknown artifact id: {artifact_id}")
        return art

    # ------------------------------------------------------------------ #
    # Recovery decisions
    # ------------------------------------------------------------------ #
    def decide_recovery(self, step_id: str, classification: str,
                        attempts: int) -> RecoveryAction:
        action = decide_recovery(classification, attempts)
        self.trace(
            "recovery_decision",
            {
                "step_id": step_id,
                "classification": classification,
                "attempts": attempts,
                "action": action.value,
            },
        )
        return action

    # ------------------------------------------------------------------ #
    # Queries used by tools (via RunContext) and the final report
    # ------------------------------------------------------------------ #
    def step_summaries(self) -> list[dict[str, Any]]:
        return self.store.step_rows()

    def provenance_lines(self, name: str) -> list[str]:
        arts = self.store.artifacts_named(name, valid_only=True)
        if not arts:
            return []
        return render_lineage(self.store, arts[-1].artifact_id)

    def artifacts_summary(self) -> list[dict[str, Any]]:
        return [
            {
                "artifact_id": a.artifact_id,
                "name": a.name,
                "kind": a.kind,
                "path": a.path,
                "sha256": a.meta.get("sha256"),
                "typed_identity": a.meta.get("typed_identity"),
                "valid": a.valid,
            }
            for a in self.store.all_artifacts(valid_only=False)
        ]

    def close(self) -> None:
        self.store.close()
