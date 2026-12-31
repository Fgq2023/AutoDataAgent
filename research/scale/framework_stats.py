"""Recheck the actual framework deliveries and compute per-family medians."""
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median,mean
import json
import sys

from analyze import encode, require, save_csv
from inputs import sha

ARMS=('cube','slice','late','prove_cube','adaptive','av_slice','proof_slice')
FIDS=('F1','F2','T1','T2')


def audit(folder, goldfile):
    gold=json.loads(goldfile.read_bytes())
    records=json.loads((folder/'results.json').read_bytes())
    expected={(a,f,i) for a in ARMS for f in FIDS for i in range(1,4)}
    require(len(records)==len(expected) and
            {(r['arm'],r['family'],r['repeat']) for r in records}==expected,'missing or repeated session')
    times=defaultdict(list)
    checked=0
    for record in records:
        a,f,i=record['arm'],record['family'],record['repeat']
        base=folder/f'r{i}_{f}_{a}'/Path(record['run_dir'].replace('\\','/')).name
        require(record['correct'] and not record['errors'] and len(record['attempts'])==9 and
                len(record['verification'])==9 and record['status']=='finished',f'incomplete {f} {a}')
        trace=json.loads((base/'trace.json').read_bytes())
        require(sum(e['event']=='step_attempt' for e in trace)==9 and
                trace[-1]['event']=='run_finished' and not any(e['event']=='model_request' for e in trace),
                'unexpected native trace')
        require(len(record['artifacts'])==9 and
                {r['name'] for r in record['artifacts']}=={f'q{n}' for n in range(9)},'coverage')
        for art in record['artifacts']:
            path=base/art['path']
            require(art['valid'] and sha(path)==art['sha256'],'invalid output version')
            index=int(art['name'][1:])
            with path.open(encoding='utf-8') as file:
                vals=list(csv.DictReader(file))
            decoded={row['group']:json.loads(row['value_json']) for row in vals}
            require(len(vals)==len(decoded) and encode(decoded)==encode(gold[f][index]),'external score')
            checked+=1
        times[f,a].append(record['elapsed_ns'])
    totals={a:{f:median(times[f,a]) for f in FIDS} for a in ARMS}
    winner=min(('cube','slice','late'),key=lambda a:sum(totals[a].values()))
    results=dict(sessions=len(records),outputs=checked,medians_ns=totals,fastest_direct=winner,
        vs_fastest_direct={a:mean(1-totals[a][f]/totals[winner][f] for f in FIDS) for a in ARMS},
        total_ns={a:sum(t.values()) for a,t in totals.items()})
    (folder/'analysis.json').write_text(json.dumps(results,indent=2),encoding='utf8')
    save_csv(folder/'summary.csv',[{'arm':a,**{f+'_ns':ns for f,ns in t.items()},
                                   'sum_ns':sum(t.values()),'macro':results['vs_fastest_direct'][a]}
                                  for a,t in totals.items()])
    print(json.dumps(results,indent=2))
    return results


if __name__=='__main__':
    audit(*map(Path,sys.argv[1:]))
