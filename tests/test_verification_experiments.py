"""No external datasets or model access required."""
import json
import sqlite3
from collections import Counter
from contextlib import closing

import pytest

from agent.tools.builtins._io import df_meta
from agent.verification.semantic import join_key_counts
from agent.core.types import Artifact
from research.actions import Request, run_action, requests
from research.analyze import tied
from research.controlled import build, execute, stage, truth, EXPRESSIONS
from research.families import _synthetic
from research.grade import compare
from research.twins import twins, decide, stage as twin_db


def test_refund_control_and_semantically_wrong_plan_are_distinguished(tmp_path):
    fid, rows = next(_synthetic())
    dbfile = tmp_path / "data" / "source.db"
    dbfile.parent.mkdir()
    build(dbfile, rows)
    gold = truth(fid, rows)
    assert gold == ({"East":85, "West":70}, 155)
    observations = {}
    for state, terms in EXPRESSIONS.items():
        frames, info = execute(dbfile, tmp_path / "runs", terms)
        assert len(info["identities"]) == 4
        with closing(stage(dbfile, frames, terms[1])) as db:
            observations[state] = {}
            for arm in ("keep", "suffix", "direct", "code", "full", "local"):
                outcomes = [json.loads(run_action(arm, db, terms, q)[0]) for q in requests(fid)]
                observations[state][arm] = tuple(v == expected for v, expected in zip(outcomes, gold))
            with pytest.raises(sqlite3.OperationalError):
                db.execute("DELETE FROM facts")
    assert observations["clean"]["keep"] == (True, True)
    assert observations["up"]["keep"] == observations["down"]["keep"] == (False, False)
    assert observations["up"]["suffix"] == (False, False)
    assert observations["down"]["suffix"] == (True, True)
    assert observations["challenge"]["keep"] == (False, True)
    assert all(all(arms[a]) for arms in observations.values() for a in ("code","full","local","direct"))


def test_key_counts_can_reject_equal_size_wrong_join(tmp_path):
    import pandas as pd
    def table(name, keys):
        df = pd.DataFrame(dict(k=keys))
        df.to_csv(tmp_path / name, index=False)
        return Artifact(artifact_id=name, name=name, kind="dataframe", path=name,
                        meta=df_meta(df), valid=True, created_at="")
    left, right = table("l", ["001", "1"]), table("r", ["001","001","1"])
    params = dict(on="k", how="inner", cardinality="one_to_many")
    good = join_key_counts(table("g", ["1","001","001"]), [left,right], params, tmp_path)
    bad = join_key_counts(table("b", ["1","1","001"]), [left,right], params, tmp_path)
    assert good.passed and not bad.passed


def test_candidate_indistinguishability_and_exact_fallback():
    visible, truth_vectors, incorrect = [], [], Counter()
    for rows, t, answer in twins(4, 8, 16, False):
        with closing(sqlite3.connect(":memory:")) as db:
            twin_db(db, rows)
            visible.append(db.execute("SELECT * FROM terminal ORDER BY g").fetchall())
            truth_vectors.append(answer)
            for strategy in ["distance","spot","adaptive","delta","direct"]:
                delivered = json.loads(decide(strategy, db, Request("flag",t))[0])
                incorrect[strategy] += int(answer != delivered)
    assert visible[0] == visible[1] and truth_vectors[0] != truth_vectors[1]
    assert incorrect["distance"] == incorrect["spot"] == 1
    assert incorrect["direct"] == incorrect["delta"] == incorrect["adaptive"] == 0


def test_ties_and_grader_exclude_support_mismatch():
    rule = dict(relative_tolerance=1e-9, absolute_tolerance=1e-8)
    assert tied({"direct":100, "keep":105, "full":106}, .05) == ["direct","keep"]
    assert compare({"001":3}, {"1":3}, rule)["status"] == "group_error"
    assert compare({"001":4}, {"001":3}, rule)["status"] == "numeric_error"
    assert compare({"001":3+1e-12}, {"001":3}, rule)["status"] == "correct"
