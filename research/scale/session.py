"""One isolated local SQL conversation, with a charged, per-session cache.

No answers, fault information or future questions are passed into Online.
The batch reference explicitly receives future cuts, and is scored separately.
"""
import bisect
from collections import defaultdict
import json
import time

import duckdb
from inputs import files, plan

clock=time.perf_counter_ns


def turns(edges):
    a,b,c,d=edges
    return [((c+d)//2,50),((b+c)//2,10),((a+b)//2,50),((c+d)//2,5),
            ((2*b+c)//3,20),((c+2*d)//3,15),((2*a+b)//3,60),((b+c)//2,None)]


def fingerprint(paths):
    # Frozen inputs already compared to the pinned SHA256 manifest by the harness.
    stamps=[]
    for path in paths:
        s=path.stat()
        stamps.append((s.st_size,s.st_mtime_ns,s.st_ino))
    return stamps


def certify(total,known,cut,pct):
    """For any integer score, tail counts are nonincreasing with the cutoff."""
    if cut in known:
        lower=upper=known[cut]
    else:
        lower=max((n for k,n in known.items() if k>cut),default=0)
        upper=min((n for k,n in known.items() if k<cut),default=total)
    if not 0<=lower<=upper<=total:
        raise ValueError('invalid bound')
    if pct is None:
        return lower if lower==upper else None
    if 100*lower>=pct*total:
        return True
    if 100*upper<pct*total:
        return False
    return None


def project(total,count,pct):
    return count if pct is None else count*100>=pct*total


def key(row):
    if any(x is None or '|' in str(x) for x in row):
        raise ValueError('invalid grouping key')
    return '|'.join(map(str,row))


class Online:
    """The chosen arm has access to its own history, SQL and immutable files."""
    def __init__(self,db,keys,relation,minimum,method):
        self.db,self.keys,self.minimum,self.method=db,keys,minimum,method
        self.source=f'({relation}) origin_data'
        self.grouping=f' GROUP BY {keys}'
        self.minimum_clause=f' HAVING count(*)>={minimum}'
        self.nkeys=len(keys.split(','))
        self.known={}
        self.total={}
        self.distribution={}
        self.calls=[]
        self.queries=0
        self.fallbacks=0
        self.history=None

    def _sql(self,query,label,raw=True):
        t=clock()
        try:
            return self.db.execute(query).fetchall()
        finally:
            self.calls.append(dict(label=label,raw=raw,elapsed_ns=clock()-t))

    def _counts(self,cuts):
        fields=','.join(f'count_if(x>={v})' for v in cuts)
        # Inline the original relation so DuckDB may push projections through it.
        src='joined_cache' if self.method in ('slice','late') else self.source
        rows=self._sql(f'SELECT {self.keys},count(*),{fields} FROM {src}'
                       +self.grouping+self.minimum_clause,'counts',src!='joined_cache')
        seen=set()
        for row in rows:
            g=key(row[:self.nkeys])
            if g in seen:
                raise ValueError('duplicate key')
            seen.add(g)
            n=row[self.nkeys]
            if self.total.setdefault(g,n)!=n:
                raise ValueError('denominator drift')
            table=self.known.setdefault(g,{})
            table.update(zip(cuts,row[self.nkeys+1:]))
        if not seen or seen!=set(self.total):
            raise ValueError('support drift')

    def _cube(self):
        # Cutoffs are confined to the advertised range. Clamp only outside it.
        lo,hi=self.edges[0],self.edges[-1]
        src='joined_cache' if self.method=='late' else self.source
        rows=self._sql(f"""SELECT {self.keys}, greatest({lo-1},least({hi},x)) AS value,
                      count(*) FROM {src} GROUP BY ALL""",'cube',src!='joined_cache')
        groups=defaultdict(list)
        for row in rows:
            groups[row[:self.nkeys]].append(row[-2:])
        result={}
        for group,entries in groups.items():
            n=sum(v for _,v in entries)
            if n<self.minimum:
                continue
            g=key(group)
            if g in result or self.total.setdefault(g,n)!=n:
                raise ValueError('cube group mismatch')
            self.known.setdefault(g,{})
            values,prefix=[],[0]
            for score,count in sorted(entries):
                values.append(score)
                prefix.append(prefix[-1]+count)
            result[g]=(values,prefix)
        if not result or set(result)!=set(self.total):
            raise ValueError('missing groups')
        self.distribution=result

    def _look(self,g,cut):
        scores,counts=self.distribution[g]
        return self.total[g]-counts[bisect.bisect_left(scores,cut)]

    def report(self,edges,lookahead=()):
        self.edges=tuple(edges)
        if self.method=='cube':
            self._cube()
            for g in self.total:
                self.known[g]={e:self._look(g,e) for e in self.edges}
        else:
            if self.method in ('slice','late'):
                self._sql('CREATE TEMPORARY TABLE joined_cache AS SELECT * FROM '+self.source,
                          'build_slice')
            self._counts(sorted(set(self.edges).union(lookahead)))
        return {g:[n]+[self.known[g][e] for e in self.edges] for g,n in self.total.items()}

    def answer(self,cut,pct):
        if not self.edges[0]<=cut<=self.edges[-1]:
            raise ValueError('cut outside supported range')
        self.queries+=1
        if self.distribution:
            return ({g:project(n,self._look(g,cut),pct) for g,n in self.total.items()},
                    {'route':'cube_hit','unresolved':0})
        if cut in next(iter(self.known.values())):
            return ({g:project(n,self.known[g][cut],pct) for g,n in self.total.items()},
                    {'route':'count_hit','unresolved':0})
        if self.method=='late' and self.queries>=2:
            capacity=len(self.total)*(self.edges[-1]-self.edges[0]+2)
            if 4*capacity<=sum(self.total.values()):
                self._cube()
                return ({g:project(n,self._look(g,cut),pct) for g,n in self.total.items()},
                        {'route':'late_cube','unresolved':len(self.total)})
        if self.method in ('raw','slice','late'):
            self._counts([cut])
            return ({g:project(n,self.known[g][cut],pct) for g,n in self.total.items()},
                    {'route':'direct_'+self.method,'unresolved':len(self.total)})
        if self.method not in ('prove_scan','prove_cube','adaptive'):
            raise ValueError('unexpected batch miss')
        out={}
        mass=0
        for g,n in self.total.items():
            answer=certify(n,self.known[g],cut,pct)
            if answer is None:
                mass+=n
            else:
                out[g]=answer
        stats={'unresolved':len(self.total)-len(out),'mass':mass}
        if not mass:
            return out,dict(stats,route='proved')
        total=sum(self.total.values())
        capacity=len(self.total)*(self.edges[-1]-self.edges[0]+2)
        if self.method=='adaptive':
            count_only=((self.queries==1 and 4*mass<=total)
                        or (not self.fallbacks and 4*capacity>total))
        else:
            count_only=self.method=='prove_scan'
        self.fallbacks+=1
        if count_only:
            self._counts([cut])
        else:
            self._cube()
        # Use the exact scan even for certified groups, while checking the bound.
        for g,n in self.total.items():
            count=self.known[g][cut] if count_only else self._look(g,cut)
            exact=project(n,count,pct)
            if g in out and out[g]!=exact:
                raise ValueError('certificate falsified')
            out[g]=exact
        return out,dict(stats,route='fallback_count' if count_only else 'fallback_cube')


def measure(raw, fid, arm, cfg, expected):
    """Return serialized answers first. Only the external evaluator can grade them."""
    record={'fid':fid,'arm':arm,'timeline':[],'sql':[],'error':None}
    outputs=[]
    edges=cfg['edges'][fid[0] if fid.startswith('S') else fid]
    minimum=cfg['min_group'][fid[0]]
    requests=turns(edges)
    if arm=='batch1':
        requests=requests[:1]
    db=None
    start=clock()
    try:
        paths=files(raw,fid)
        if expected!=fingerprint(paths):
            raise ValueError('snapshot drift at entry')
        db=duckdb.connect(':memory:',config={'threads':cfg['threads'],'memory_limit':cfg['memory'],
                                           'preserve_insertion_order':False})
        keys,relation=plan(paths,fid)
        runner=Online(db,keys,relation,minimum,arm)
        record['sql']=runner.calls
        extra=[v for v,_ in requests] if arm.startswith('batch') else []
        result=runner.report(edges,extra)
        route={'route':'initial'}
        for i in range(len(requests)+1):
            if i:
                result,route=runner.answer(*requests[i-1])
            payload=json.dumps(result,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
            if expected!=fingerprint(paths):
                raise ValueError('source drift before publication')
            outputs.append(payload)
            record['timeline'].append(dict(route,t_ns=clock()-start,bytes=len(payload),
                                          groups=len(result),sql_calls=len(runner.calls)))
    except Exception as exc:
        record['error']=f'{type(exc).__name__}: {exc}'
    finally:
        t=clock()
        if db is not None:
            db.close()
        record.update(elapsed_ns=clock()-start,close_ns=clock()-t)
    return record,outputs
