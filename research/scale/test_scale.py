"""Fast tests with exact integers and counterfactual histories. No data downloads."""
import json
from collections import Counter
from itertools import combinations_with_replacement
from pathlib import Path

import duckdb
import pytest

from independent import answers
from session import Online,certify,turns,measure,fingerprint
from inputs import files

CFG=json.loads(Path(__file__).with_name("protocol.json").read_bytes())


def test_all_small_multisets_and_equality():
    proven=0
    abstained=0
    for n in range(1,7):
        for values in combinations_with_replacement(range(-1,6),n):
            tail=lambda k:sum(v>=k for v in values)
            known={i:tail(i) for i in (0,2,4)}
            for cutoff in range(5):
                for pct in (0,25,50,70,100,None):
                    v=certify(n,known,cutoff,pct)
                    if v is None:
                        abstained+=1
                        continue
                    proven+=1
                    if pct is None:
                        assert type(v) is int and v==tail(cutoff)
                    else:
                        assert type(v) is bool and v==(100*tail(cutoff)>=pct*n)
    assert proven>10000 and abstained>5000


def test_identical_history_opposite_truth():
    # Same counts at 0/15/30/60 and n=4. At 45 the true count is 1 or 2.
    seen=[]
    for values in ((0,0,44,46),(0,0,45,46)):
        with duckdb.connect() as con:
            source="SELECT 'one' AS g, x FROM (VALUES "+','.join(f'({v})' for v in values)+") t(x)"
            s=Online(con,'g',source,1,'adaptive')
            q0=s.report((0,15,30,60))
            answer,meta=s.answer(45,50)
            assert meta['route'].startswith('fallback_') and meta['unresolved']==1
            seen.append((q0,answer))
    assert seen[0][0]==seen[1][0]
    assert seen[0][1]=={'one':False} and seen[1][1]=={'one':True}


@pytest.mark.parametrize('arm',CFG['arms'])
def test_raw_cube_and_proofs_match_entire_delivery(arm):
    edges=(0,15,30,60)
    groups={'k':Counter([-70,0,7,8,15,16,17,18,19,20,22,65,90,600]),
            'j':Counter([0,1,15,22,30,42,44,45,45,45,45,50,55,59,60,105]),'tiny':Counter([5])}
    source="SELECT * FROM (VALUES "+','.join(
        f"('{k}',{v})" for k,c in groups.items() for v in c.elements())+") t(g,x)"
    wanted=answers(groups,edges,2)
    questions=turns(edges)[:1 if arm=='batch1' else 8]
    with duckdb.connect() as db:
        client=Online(db,'g',source,2,arm)
        first=client.report(edges,[v for v,_ in questions] if arm.startswith('batch') else ())
        result=[first]+[client.answer(*turn)[0] for turn in questions]
        assert json.dumps(result,sort_keys=True)==json.dumps(wanted[:len(result)],sort_keys=True)
        with pytest.raises(ValueError):
            client.answer(61,50)


def test_changed_snapshot_fails_before_answers(tmp_path):
    for name in ['taxi.parquet','zones.csv']:
        (tmp_path/name).write_bytes(b'placeholder')
    fp=fingerprint(files(tmp_path,'T1'))
    (tmp_path/'zones.csv').write_bytes(b'changed source')
    record,answers=measure(tmp_path,'T1','adaptive',CFG,fp)
    assert 'drift' in record['error'] and not answers


def test_bounds_do_not_assert_equality_or_use_sample_proportions():
    assert certify(100,{15:11,30:10},22,10) is True
    assert certify(100,{15:10,30:9},22,10) is None
    assert certify(100,{15:9,30:0},22,10) is False
    assert certify(100,{15:9,30:0},22,None) is None
    assert certify(100,{15:9,30:9},22,None)==9
    with pytest.raises(ValueError):
        certify(100,{15:9,30:10},22,10)
