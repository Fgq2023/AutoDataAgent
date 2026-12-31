"""Resume just the slow book_tags.csv transfer separately; never overwrite a completed input."""
from research.scope6_fetch import ROOT,REV
import hashlib,json,subprocess,re,shutil
def main():
    target=ROOT/"download/B/data/book_tags.csv"
    if target.exists():return
    part=target.with_suffix(".csv.part")
    alt=target.with_suffix(".csv.resumed")
    header=target.with_suffix(".csv.headers")
    if not alt.exists() and part.exists():shutil.copyfile(part,alt)
    url=f"https://hf-mirror.com/datasets/zjunlp/LongDS/resolve/{REV}/data/longds/business/goodbooks_10k/task1/data/goodbooks-10k/book_tags.csv"
    for i in range(3):
        size=alt.stat().st_size if alt.exists() else 0
        cmd=["curl.exe","--proto","=https","--proto-redir","=https","-fsSL","--max-filesize","40000000","--max-time","1100",
             "--connect-timeout","20","-D",str(header),"-o",str(alt)]
        proc=subprocess.run(cmd+(["-C","-"] if size else [])+[url])
        if proc.returncode==33:
            alt=target.with_suffix(".csv.download")
            continue
        if proc.returncode:continue
        b=alt.read_bytes()
        assert b.startswith(b"goodreads_book_id,tag_id,count") and b.count(b"\n")>900000
        hs=header.read_text(encoding="latin1")
        ranges=re.findall(r"content-range: bytes (\d+)-(\d+)/(\d+)",hs,re.I)
        if size:assert ranges and int(ranges[-1][0])==size and len(b)==int(ranges[-1][2])
        sha=hashlib.sha256(b).hexdigest()
        checks=re.findall(r'(?:x-linked-etag|etag):\s*"?([0-9a-f]{64})"?\s*$',hs,re.M|re.I)
        if checks:assert sha in checks
        if target.exists():assert hashlib.sha256(target.read_bytes()).hexdigest()==sha
        else:
            alt.rename(target)
            target.with_suffix(".csv.origin").write_text(json.dumps(dict(url=url,sha256=sha,size=len(b))),encoding="utf8")
        print(len(b),sha,flush=True)
        return
    raise RuntimeError("tag download incomplete")
if __name__=="__main__":main()
