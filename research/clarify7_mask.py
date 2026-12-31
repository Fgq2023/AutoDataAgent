"""Export shuffled model evidence for an offline reader. Do not supply this directory to a model."""
from random import Random
import secrets
from research.clarify7_review import T,ROOT,ARMS,OUT,read,save,keys

def export():
    folder=ROOT/"masked"
    folder.mkdir(exist_ok=True)
    token=ROOT/"mask_key.json"
    if not token.exists():
        rng=Random(secrets.randbits(128))
        save(token,{k:dict(zip("ABCD",rng.sample(list(ARMS),4))) for k in keys()})
    mapping=read(token)
    for k in keys():
        path=folder/(k+".json")
        if path.exists() or not all((OUT/a/(k+".json")).is_file() for a in ARMS):continue
        r=read(T/"first"/k/"record.json")
        data={"first":{l:r.get(l) for l in ("status","rows","sql")},"reviews":{}}
        for tag,a in mapping[k].items():
            d=read(OUT/a/(k+".json"))
            h=[]
            for e in d["history"]:
                step={s:e.get(s) for s in ("initial","issue","action","reason","question","error") if e.get(s)}
                if "tests" in e:
                    step["tests"]=[{s:t[s] for s in ("test","columns","rows","error") if s in t} for t in e["tests"]]
                h.append(step)
            data["reviews"][tag]=h
        save(path,data)
    print("Available",sorted(p.stem for p in folder.glob("*.json")))
if __name__=="__main__":export()
