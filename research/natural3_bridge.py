"""Codex transport. Only send the explicitly queued prompt text. No SQL execution."""
from concurrent.futures import ThreadPoolExecutor
import argparse, json, re, shutil, subprocess, time
from pathlib import Path
MODEL = "gpt-6.3-astra"
def exchange(prompt, blank):
    exe = shutil.which("codex")
    if not exe:
        raise FileNotFoundError("Codex CLI required")
    cmd = [exe,"exec","--model",MODEL,"--effort","medium","--sandbox","read-only",
           "--ephemeral","--no-read-memories","--no-subagents","--web-search","disabled",
           "--skip-git-repo-check","--ignore-user-config","--json","-"]
    start = time.perf_counter()
    p = subprocess.run(cmd,cwd=blank,input=prompt,encoding="utf-8",errors="replace",
                       capture_output=True,timeout=245)
    messages,other,errors=[],[],[]
    usage=None
    for line in p.stdout.splitlines():
        if not line.startswith("{"):continue
        e=json.loads(line)
        if e["type"]=="turn.completed":usage=e.get("usage")
        if e["type"] in ("error","turn.failed"):
            errors.append(str(e.get("message",e.get("error","error")))[:200])
        if e["type"] in ("item.started","item.completed"):
            item=e["item"]
            if item["type"]=="agent_message":
                if e["type"]=="item.completed" and item.get("phase")!="commentary":
                    messages.append(item["text"])
            elif item["type"]=="error":
                errors.append((item.get("message") or "CLI transport event")[:180])
            elif item["type"] not in ("reasoning","plan"):
                other.append(item["type"])
    return dict(model_requested=MODEL,elapsed=round(time.perf_counter()-start,3),usage=usage,
                cli_returncode=p.returncode,tools=other,answer=messages[-1] if messages and not other and p.returncode==0 else None,
                rejected_message=messages[-1] if messages and (other or p.returncode) else None,
                errors=errors if p.returncode==0 else errors+[p.stderr[-250:]])
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("folder",type=Path)
    ap.add_argument("--limit",required=True,type=int)
    ap.add_argument("--jobs",type=int,default=3)
    args=ap.parse_args()
    root=args.folder.resolve()
    blank=root.parent/"empty"
    if not blank.is_dir() or list(blank.iterdir()): raise ValueError("Need an empty model workspace")
    def call(path):
        name=path.stem
        entry=json.loads(path.read_bytes())
        if entry.keys()!={"prompt"} or len(entry["prompt"])>44000:raise ValueError("invalid request")
        try:
            msg=exchange(entry["prompt"],blank)
        except Exception as exc:
            msg=dict(answer=None,usage=None,errors=[type(exc).__name__])
        tmp=root/(name+".tmp")
        tmp.write_text(json.dumps(msg,ensure_ascii=False),encoding="utf8")
        tmp.rename(root/(name+".reply"))
        print(name, "ok" if msg["answer"] else "no answer",msg.get("elapsed"),flush=True)
        return bool(msg["answer"])
    seen=set()
    deadline=time.time()+280
    futures=[]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        while time.time()<deadline:
            for p in sorted(root.glob("*.request")):
                if p in seen or p.with_suffix(".reply").exists():continue
                if not re.fullmatch(r'[RGV]\d\d(?:_[a-z0-9]+)?',p.stem) or p.is_symlink():continue
                seen.add(p)
                futures.append(pool.submit(call,p))
                deadline=time.time()+280
                if len(seen)>=args.limit:break
            if len(seen)>=args.limit or (root/"done").exists():break
            if futures and len([f for f in futures if f.done() and not f.result()])>=3:break
            time.sleep(.25)
    print("Transport replies",len(seen),flush=True)
if __name__=="__main__": main()
