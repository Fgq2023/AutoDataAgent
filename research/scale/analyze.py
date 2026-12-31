"""Independent post-run grading. No time is spent here inside a strategy."""
import argparse
import collections
import csv
import hashlib
import json
import statistics
from pathlib import Path

from inputs import sha

HERE=Path(__file__).parent.resolve()
median=statistics.median


def encode(obj):
    return json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()


def save_csv(dest, rows):
    with dest.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def require(ok,reason):
    if not ok:
        raise ValueError(reason)


def load_round(out,run,gold,cfg):
    folder=out/f'round{run}'
    complete=json.loads((folder/'complete.json').read_bytes())
    require(complete['locked_sha']==sha(out/'lock.json') and
            complete['log_sha']==sha(folder/'sessions.jsonl') and
            complete['outputs_sha']==sha(folder/'answers.json'),'run evidence hash mismatch')
    store=json.loads((folder/'answers.json').read_bytes())
    require(all(hashlib.sha256(s.encode()).hexdigest()==k for k,s in store.items()),'corrupt answers')
    logs=[json.loads(line) for line in (folder/'sessions.jsonl').read_bytes().splitlines()]
    assigned={(fid,arm,i) for fid in cfg['family_order'] for arm in cfg['arms'] for i in range(cfg['blocks'])}
    require(len(logs)==len(assigned)==complete['sessions'] and all(s['run']==run for s in logs),
            'number of sessions or round mismatch')
    require({(s['fid'],s['arm'],s['block']) for s in logs}==assigned,'missing assignment')
    rows=[]
    counts=collections.Counter()
    failures=[]
    for s in logs:
        fid,arm=s['fid'],s['arm']
        required=2 if arm=='batch1' else 9
        steps=s['timeline']
        n_ok=0
        wrong=0
        prev=0
        for q in range(required):
            status='missing'
            tick=steps[q] if q<len(steps) else {}
            if tick:
                ref=tick['ref']
                content=store[ref].encode()
                require(len(content)==tick['bytes'] and tick['t_ns']>prev,'time or size inconsistent')
                if encode(gold[fid][q])==content:
                    status='correct'
                    n_ok+=1
                else:
                    status='wrong'
                    wrong+=1
            if status!='correct':
                failures.append(dict(family=fid,arm=arm,q=q,block=s['block'],error=s['error'],status=status))
            counts[status]+=1
            rows.append(dict(run=run,block=s['block'],position=s['pos'],family=fid,arm=arm,q=q,
                  route=tick.get('route',''),unresolved=tick.get('unresolved',''),mass=tick.get('mass',''),
                  groups=tick.get('groups',''),ns=tick.get('t_ns',''),delta_ns=tick['t_ns']-prev if tick else '',
                  sql=tick.get('sql_calls',''),status=status,ref=tick.get('ref','')))
            if tick:
                prev=tick['t_ns']
        s['all_correct']=n_ok==required and not s['error'] and len(steps)==required
        s['wrong']=wrong
        if s['error']:
            counts['session_error']+=1
    require(set(gold)==set(cfg['family_order']) and all(len(v)==9 for v in gold.values()),'wrong gold file')
    save_csv(folder/'decisions.csv',rows)
    return logs,dict(counts=counts,failures=failures,correct_sessions=sum(s['all_correct'] for s in logs),
                     sessions=len(logs),total_ns=sum(s['elapsed_ns'] for s in logs))


def compare(rows,cfg,scope,arms):
    costs={a:{f:rows[f,a]['ns'] for f in scope} for a in arms+['adaptive']}
    eligible=[a for a in arms if all(rows[f,a]['complete'] for f in scope)]
    require(eligible,'no eligible comparator')
    av=costs['adaptive']
    winner=min(eligible,key=lambda a:sum(costs[a].values()))
    def score(other):
        ratios={f:1-av[f]/other[f] for f in scope}
        return dict(macro=statistics.mean(ratios.values()),pooled=1-sum(av.values())/sum(other.values()),
                    by_family=ratios,total_baseline_ns=sum(other.values()),total_av_ns=sum(av.values()))
    envelope={f:min(costs[a][f] for a in eligible) for f in scope}
    return dict(winner=winner,**score(costs[winner]),envelope=score(envelope),
                vs_each={a:score(costs[a])['macro'] for a in eligible},
                by_family_best={f:min(eligible,key=lambda a:costs[a][f]) for f in scope})


def analyze(out,gold_file,runs):
    cfg=json.loads((HERE/'protocol.json').read_bytes())
    lock=json.loads((out/'lock.json').read_bytes())
    for filename,digest in lock['code'].items():
        require(hashlib.sha256((HERE/filename).read_bytes().replace(b'\r\n',b'\n')).hexdigest()==digest,
                'locked file changed: '+filename)
    gold=json.loads(gold_file.read_bytes())
    summary={'gold':sha(gold_file),'groups':{f:len(q[0]) for f,q in gold.items()},'rounds':{}}
    allrows=[]
    for run in runs:
        logs,r=load_round(out,run,gold,cfg)
        summary['rounds'][run]=r
        r['horizons']={}
        r['routes']={}
        primary=cfg['primary']
        stress=[f for f in cfg['family_order'] if f not in primary]
        agg=collections.defaultdict(list)
        for s in logs:
            agg[s['fid'],s['arm']].append(s)
        for horizon in cfg['prefix']:
            rows={}
            for (fid,arm),group in agg.items():
                if (arm=='batch1' and horizon!=1) or (arm=='batch8' and horizon!=8):
                    continue
                times=[]
                extra=[]
                raw=[]
                post=[]
                schedules=set()
                for s in group:
                    if len(s['timeline'])<=horizon:
                        continue
                    endpoint=s['timeline'][horizon]
                    times.append(endpoint['t_ns'])
                    post.append(endpoint['t_ns']-s['timeline'][0]['t_ns'])
                    raw.append(sum(t['raw'] for t in s['sql'][:endpoint['sql_calls']]))
                    if horizon==len(s['timeline'])-1:
                        extra.append(s['elapsed_ns'])
                    schedules.add(tuple(q['route'] for q in s['timeline'][1:horizon+1]))
                ok=all(s['all_correct'] for s in group)
                item=dict(run=run,scope='public' if fid in primary else 'synthetic',family=fid,arm=arm,
                          q=horizon,complete=ok,median_raw_queries=median(raw) if raw else None,
                          ns=median(times) if times else None,post_ns=median(post) if post else None,
                          close_included_ns=median(extra) if extra else None,
                          lo_ns=min(times) if times else None,hi_ns=max(times) if times else None,
                          routes=' / '.join(' '.join(seq) for seq in sorted(schedules)))
                allrows.append(item)
                rows[fid,arm]=item
                if horizon==8 and arm in ('adaptive','prove_scan','prove_cube'):
                    r['routes'].setdefault(fid,{})[arm]=item['routes']
            if not all(rows[f,'adaptive']['complete'] for f in primary):
                r['horizons'][horizon]={'pass':False,'reason':'incomplete adaptive'}
                continue
            static=compare(rows,cfg,primary,cfg['online_static'])
            direct=compare(rows,cfg,primary,cfg['direct'])
            block_ratios=[]
            for block in range(cfg['blocks']):
                base=static['winner']
                def sub(f,a):
                    return next(x for x in agg[f,a] if x['block']==block)['timeline'][horizon]['t_ns']
                block_ratios.append(statistics.mean(1-sub(f,'adaptive')/sub(f,base) for f in primary))
            point={'static':static,'direct':direct,'paired_block_macro':block_ratios,
                   'stress':compare(rows,cfg,stress,cfg['online_static']),
                   'stress_direct':compare(rows,cfg,stress,cfg['direct']),
                   'pass':static['macro']>=cfg['savings']}
            if horizon in cfg['primary_prefix']:
                point['lookahead']=compare(rows,cfg,primary,[f'batch{horizon}'])
            if horizon==8:
                closed={k:dict(v,ns=v['close_included_ns']) for k,v in rows.items()}
                point['with_close']=compare(closed,cfg,primary,cfg['online_static'])
            r['horizons'][horizon]=point
        r['pass']=all(r['horizons'][k]['pass'] for k in cfg['primary_prefix'])
        print(run, r['counts'],r['correct_sessions'],r['pass'])
        for k,p in r['horizons'].items():
            print(k,[(a,p[a]['winner'],round(p[a]['macro']*100,2),round(p[a]['pooled']*100,2))
                    for a in ('static','direct','stress','lookahead') if a in p])
    summary['gate']=len(runs)==cfg['runs'] and all(r['pass'] for r in summary['rounds'].values())
    save_csv(out/'summary.csv',allrows)
    (out/'analysis.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
    return summary


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out',type=Path)
    cli.add_argument('gold_file',type=Path)
    cli.add_argument('--first',action='store_true')
    args=cli.parse_args()
    analyze(args.out,args.gold_file,[1] if args.first else [1,2])
