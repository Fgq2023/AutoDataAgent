"""Check at-least-k claims against a trusted enumeration of the current scope.

This module verifies arithmetic and coverage, not the reliability of a model.
An upstream NO or the absence of a cache key is never a negative observation.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Hashable, Iterable, Mapping

from agent.core.types import CheckResult


class Decision(str, Enum):
    YES = "YES"
    NO = "NO"
    UNKNOWN = "UNKNOWN"


def _nat(x: int) -> bool:
    return type(x) is int and x >= 0


@dataclass(frozen=True)
class EvidenceKey:
    """Both identities must include everything on which this decision depends.

    A content-based identity may be shared across rows only for a pure judge.
    Put row ID, snapshot, context or other dependencies into the key otherwise.
    """
    predicate: str
    input_version: str

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() for v in (self.predicate, self.input_version)):
            raise ValueError("both evidence identities are required")


@dataclass(frozen=True)
class CountBounds:
    """Counters for distinct rows. A pending row is not yet inspected.

    unknown denotes a completed but inconclusive observation. missing_cap is
    an upper bound on extra eligible rows outside the trusted enumeration.
    None means unbounded coverage loss. Zero requires an explicit closed scope.
    """
    yes: int
    no: int
    unknown: int
    pending: int
    missing_cap: int | None

    def __post_init__(self):
        if not all(_nat(v) for v in (self.yes, self.no, self.unknown, self.pending)):
            raise ValueError("invalid evidence counters")
        if self.missing_cap is not None and not _nat(self.missing_cap):
            raise ValueError("invalid missing row bound")

    @property
    def upper(self) -> int | None:
        if self.missing_cap is None:
            return None
        return self.yes + self.unknown + self.pending + self.missing_cap

    def decide(self, k: int) -> Decision:
        if not _nat(k) or k == 0:
            raise ValueError("expected a positive integer threshold")
        if self.yes >= k:
            return Decision.YES
        if self.upper is not None and self.upper < k:
            return Decision.NO
        return Decision.UNKNOWN

    def settled(self, k: int) -> bool:
        """Can any remaining *pending* observation change this three-way result?"""
        if self.decide(k) != Decision.UNKNOWN:
            return True
        return self.yes + self.pending < k and (
            self.missing_cap is None or self.yes + self.unknown + self.missing_cap >= k
        )

    def verify(self, k: int, proposed: str) -> CheckResult:
        """A submitted Boolean must be certified. UNKNOWN is an abstention."""
        decision = self.decide(k)
        valid = decision != Decision.UNKNOWN and proposed == decision.value
        return CheckResult(
            name="threshold:certificate",
            passed=valid,
            detail=f"claim={proposed}, k={k}, lower={self.yes}, upper={self.upper}, status={decision.value}",
        )


def collect(
    scope: Iterable[tuple[Hashable, EvidenceKey]],
    history: Mapping[EvidenceKey, bool | None],
    *,
    missing_cap: int | None,
) -> CountBounds:
    """Rebuild coverage from current scope and exact keyed observations only."""
    seen = set()
    yes = no = unknown = pending = 0
    for row, key in scope:
        if row is None or row in seen or not isinstance(key, EvidenceKey):
            raise ValueError("missing/duplicate row or invalid evidence key")
        seen.add(row)
        if key not in history:
            pending += 1
            continue
        result = history[key]
        if result is True:
            yes += 1
        elif result is False:
            no += 1
        elif result is None:
            unknown += 1
        else:
            raise ValueError("only True, False and None are valid observations")
    return CountBounds(yes, no, unknown, pending, missing_cap)


def resolve(
    scope: Iterable[tuple[Hashable, EvidenceKey]],
    history: dict[EvidenceKey, bool | None],
    thresholds: Iterable[int],
    observe: Callable[[EvidenceKey], bool | None],
    *,
    missing_cap: int | None,
    budget: int | None = None,
) -> CountBounds:
    """Inspect in the caller's order, sharing an exact result across identical keys.

    Leave unresolved claims UNKNOWN on budget exhaustion. A completed uncertain
    result may be revisited with a different judge under a different identity.
    """
    rows = tuple(scope)
    ks = tuple(thresholds)
    if not ks or any(not _nat(k) or k < 1 for k in ks):
        raise ValueError("empty or invalid thresholds")
    if budget is not None and not _nat(budget):
        raise ValueError("invalid budget")
    state = collect(rows, history, missing_cap=missing_cap)
    todo = {}
    for _, key in rows:
        if key not in history:
            todo[key] = todo.get(key, 0) + 1
    for i, (key, weight) in enumerate(todo.items()):
        if (budget is not None and i >= budget) or all(state.settled(k) for k in ks):
            break
        label = observe(key)
        if label is not None and type(label) is not bool:
            raise ValueError("unrecognized outcome")
        history[key] = label
        state = CountBounds(
            state.yes + weight * (label is True),
            state.no + weight * (label is False),
            state.unknown + weight * (label is None),
            state.pending - weight, missing_cap,
        )
    return state
