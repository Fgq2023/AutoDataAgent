"""Exact threshold decisions against exhaustive completions of small scopes."""
from itertools import product

import pytest

from agent.verification.threshold import CountBounds, Decision, EvidenceKey, collect, resolve


A, B, C = (EvidenceKey("late/v1", s) for s in ("a", "b", "c"))


def completion_answers(observations, cap, k):
    """Enumerate hidden labels. k missing hits already witnesses any possible YES."""
    by_key = dict(observations)
    free = [key for key, label in by_key.items() if label is None]
    outcomes = set()
    for hidden in product((False, True), repeat=len(free)):
        assigned = {**by_key, **dict(zip(free, hidden))}
        hits = sum(assigned[key] for key, _ in observations)
        for extra in range((k if cap is None else cap) + 1):
            outcomes.add(hits + extra >= k)
    if outcomes == {True}:
        return Decision.YES
    if outcomes == {False}:
        return Decision.NO
    return Decision.UNKNOWN


@pytest.mark.parametrize("cap", [0, 1, 2, None])
def test_bounds_and_settled_against_all_completions(cap):
    pending = object()
    for labels in product((True, False, None, pending), repeat=3):
        scope = list(enumerate((A, B, C)))
        memo = {key: value for (_, key), value in zip(scope, labels) if value is not pending}
        state = collect(scope, memo, missing_cap=cap)
        todo = [key for _, key in scope if key not in memo]
        for k in range(1, 6):
            current = completion_answers([(key, memo.get(key)) for _, key in scope], cap, k)
            assert state.decide(k) == current
            later = set()
            for replies in product((True, False, None), repeat=len(todo)):
                updated = {**memo, **dict(zip(todo, replies))}
                later.add(completion_answers(list(updated.items()), cap, k))
            assert state.settled(k) == (later == {current})
            for claim in ("YES", "NO", "UNKNOWN", "invalid"):
                check = state.verify(k, claim)
                correct = current != Decision.UNKNOWN and claim == current.value
                assert check.passed is correct
                assert check.status == ("passed" if correct else "failed")


@pytest.mark.parametrize("cap", [0, 1, None])
def test_budgeted_prefix_and_repeated_keys_against_brute_force(cap):
    keys = [A, B, A, C]
    for labels in product((True, False, None), repeat=3):
        actual = dict(zip((A, B, C), labels))
        for budget in (0, 1, 2, 3, None):
            calls = []
            memo = {}

            def observe(key):
                calls.append(key)
                return actual[key]

            ks = (1, 3, 5)
            out = resolve(enumerate(keys), memo, iter(ks), observe, missing_cap=cap, budget=budget)
            assert calls == [A, B, C][:len(calls)]
            assert memo == {key: actual[key] for key in calls}
            assert budget is None or len(calls) <= budget
            assert out == collect(enumerate(keys), memo, missing_cap=cap)
            for k in ks:
                visible = [(key, memo.get(key)) for key in keys]
                assert out.decide(k) == completion_answers(visible, cap, k)
                if budget is None or len(calls) < budget:
                    truth = [(key, actual[key]) for key in keys]
                    assert out.decide(k) == completion_answers(truth, cap, k)


def test_rebuild_current_scope_after_delete_expand_edit_or_predicate_change():
    memo = {A: False, B: True}
    assert collect([(1, A), (2, B)], memo, missing_cap=0).decide(1) == Decision.YES
    assert collect([(1, A)], memo, missing_cap=0).decide(1) == Decision.NO
    assert collect([(1, A), (3, C)], memo, missing_cap=0).decide(1) == Decision.UNKNOWN
    for changed in (EvidenceKey("late/v2", "a"), EvidenceKey("late/v1", "a/edited")):
        assert collect([(1, changed)], memo, missing_cap=0).pending == 1
        assert resolve([(1, changed)], memo, [1], lambda _: True, missing_cap=0).decide(1) == Decision.YES
    assert memo[A] is False


def test_stops_without_spending_on_unresolvable_unknown_or_closed_empty_scope():
    def unexpected(key):
        pytest.fail(f"unexpected observation of {key}")

    assert resolve([], {}, [1], unexpected, missing_cap=0).decide(1) == Decision.NO
    assert resolve([], {}, [1], unexpected, missing_cap=None).decide(1) == Decision.UNKNOWN
    # Settled UNKNOWN: pending B cannot reach two hits, and omitted rows might.
    out = resolve([(1, A), (2, B)], {A: None}, [2], unexpected, missing_cap=1)
    assert out == CountBounds(0, 0, 1, 1, 1)
    assert out.decide(2) == Decision.UNKNOWN
    assert not out.verify(2, "NO").passed


def test_one_shared_observation_finalizes_all_gates_and_reuses_history():
    history = {B: False}
    rows = [(1, A), (2, B), (3, C), (4, A)]
    calls = []

    def observe(key):
        calls.append(key)
        return True

    out = resolve(rows, history, [2, 4], observe, missing_cap=0)
    assert out == CountBounds(2, 1, 0, 1, 0)
    assert [out.decide(k) for k in (2, 4)] == [Decision.YES, Decision.NO]
    assert calls == [A]
    again = resolve(rows, history, [1, 2, 4], observe, missing_cap=0)
    assert again == out and calls == [A]


@pytest.mark.parametrize("bad", [-1, 1.0, True, False, "1"])
def test_no_coercion_of_counters_thresholds_or_budget(bad):
    for i in range(5):
        args = [0] * 5
        args[i] = bad
        with pytest.raises(ValueError):
            CountBounds(*args)
    with pytest.raises(ValueError):
        resolve([(1, A)], {}, [1], lambda _: True, missing_cap=0, budget=bad)
    with pytest.raises(ValueError):
        CountBounds(0, 0, 0, 0, 0).decide(bad)


@pytest.mark.parametrize("ks", [[], [0], [1, None], [True]])
def test_invalid_thresholds_rejected_before_observation(ks):
    with pytest.raises(ValueError):
        resolve([(1, A)], {}, ks, lambda _: pytest.fail("invalid request"), missing_cap=0)


@pytest.mark.parametrize("rows", [[(1, A), (1, B)], [(None, A)], [(1, "unversioned")]])
def test_invalid_scope_rejected_before_observation(rows):
    with pytest.raises(ValueError):
        resolve(rows, {}, [1], lambda _: pytest.fail("invalid scope"), missing_cap=0)


@pytest.mark.parametrize("bad", ["", "  ", None, 0])
def test_evidence_requires_nonblank_predicate_and_input_version(bad):
    with pytest.raises(ValueError):
        EvidenceKey(bad, "v")
    with pytest.raises(ValueError):
        EvidenceKey("p", bad)


@pytest.mark.parametrize("bad", [0, 1, "NO", "false", []])
def test_reject_non_boolean_observations_without_caching(bad):
    with pytest.raises(ValueError):
        collect([(1, A)], {A: bad}, missing_cap=0)
    history = {}
    with pytest.raises(ValueError):
        resolve([(1, A)], history, [1], lambda _: bad, missing_cap=0)
    assert not history
