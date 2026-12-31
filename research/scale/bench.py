"""Lock code and snapshots, then time independent arms. No access to the grading file."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import random
import sys
import time

import duckdb

from inputs import files, sha
from session import measure, fingerprint

HERE=Path(__file__).parent.resolve()
CONFIG=HERE/'protocol.json'
FROZEN=['bench.py','session.py','inputs.py','star_scale.py','scale_gold.py',
        'protocol.json','independent.py']


def snapshot(raw, cfg):
    # The project's blockwise digest covers non-SQLite local files.
    from agent.state.snapshots import digest
    inputs=sorted({p for fid in cfg['family_order'] for p in files(raw,fid)})
    return dict(source={p.relative_to(raw).as_posix():[p.stat().st_size,digest(p)] for p in inputs},
                code={p:hashlib.sha256((HERE/p).read_bytes().replace(b'\r\n',b'\n')).hexdigest()
                      for p in FROZEN},duckdb=duckdb.__version__,python=sys.version,
                platform=platform.platform())


def write(path,obj):
    path.write_text(json.dumps(obj,indent=2,ensure_ascii=False),encoding='utf8')


def main(raw,out,run):
    cfg=json.loads(CONFIG.read_bytes())
    expected=snapshot(raw,cfg)
    if run==0:
        out.mkdir(parents=True,exist_ok=False)
        write(out/'lock.json',expected)
        return
    if expected!=json.loads((out/'lock.json').read_bytes()):
        raise ValueError('source, environment or code mismatch at entry')
    dest=out/f'round{run}'
    dest.mkdir()
    moments={fid:fingerprint(files(raw,fid)) for fid in cfg['family_order']}
    rng=random.Random(cfg['seeds'][run-1])
    answers={}
    started=time.perf_counter()
    with (dest/'sessions.jsonl').open('x',encoding='utf8') as log:
        for block in range(cfg['blocks']):
            families=cfg['family_order'][:]
            rng.shuffle(families)
            for fid in families:
                arms=cfg['arms'][:]
                rng.shuffle(arms)
                for pos,arm in enumerate(arms):
                    timestamp=datetime.now(timezone.utc).isoformat()
                    record,payloads=measure(raw,fid,arm,cfg,moments[fid])
                    record.update(run=run,block=block,pos=pos,utc=timestamp)
                    for step,b in zip(record['timeline'],payloads):
                        ref=hashlib.sha256(b).hexdigest()
                        step['ref']=ref
                        if ref not in answers:
                            answers[ref]=b.decode()
                    log.write(json.dumps(record,separators=(',',':'))+'\n')
                    log.flush()
                    if record['error']:
                        print('ERROR',fid,arm,record['error'],flush=True)
                print(run,block,fid,round(time.perf_counter()-started,2),flush=True)
            write(dest/'answers.json',answers)
    if snapshot(raw,cfg)!=expected:
        raise ValueError('source or code drift during run')
    write(dest/'complete.json',dict(elapsed_s=time.perf_counter()-started,
          sessions=cfg['blocks']*len(cfg['arms'])*len(cfg['family_order']),
          locked_sha=sha(out/'lock.json'),log_sha=sha(dest/'sessions.jsonl'),
          outputs_sha=sha(dest/'answers.json')))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('raw',type=Path)
    cli.add_argument('out',type=Path)
    cli.add_argument('run',type=int,choices=[0,1,2])
    args=cli.parse_args()
    main(args.raw.resolve(),args.out.resolve(),args.run)
