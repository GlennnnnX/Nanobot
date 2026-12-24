"""Seal one or more whole planned blocks in the original order, without scoring."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
import gzip,json,shutil
from .packet import HERE,ROOT,OUT,WORK,jobs,dumps,LIMIT

def archive(n):
    for line in (HERE/"frozen.sha256").read_text().splitlines():
        digest,p=line.split("  ")
        assert sha256((ROOT/p).read_bytes()).hexdigest()==digest
    selected=[j for j in jobs()if j["block"]<=n]
    dest=OUT/f"block{n}"
    dest.mkdir(exist_ok=True,parents=True)
    target=dest/"responses.jsonl.gz"
    parts=[WORK/"responses"/(j["uid"]+".json")for j in selected]
    if not all(p.exists()for p in parts):
        raise SystemExit(f"Available {sum(p.exists()for p in parts)}/{len(parts)}, incomplete")
    finishes=Counter()
    chunks=[]
    for j,p in zip(selected,parts,strict=True):
        r=json.loads(p.read_text())
        q=r["reply"]
        t=q["usage"]
        assert r["uid"]==j["uid"]and t["prompt_tokens"]+LIMIT<=4096
        assert 0<=t["completion_tokens"]<=LIMIT
        assert t["prompt_tokens"]+t["completion_tokens"]==t["total_tokens"]
        assert type(r["final"])is str and type(q["content"])is str
        finishes[q["finish"]]+=1
        chunks.append(dumps(r)+"\n")
    buf="".join(chunks).encode()
    for earlier in range(1,n):
        p=OUT/f"block{earlier}"/target.name
        if p.exists():assert buf.startswith(gzip.decompress(p.read_bytes()))
    if target.exists():
        assert gzip.decompress(target.read_bytes())==buf
    else:
        target.write_bytes(gzip.compress(buf,mtime=0))
    (dest/"SHA256SUMS").write_text(sha256(target.read_bytes()).hexdigest()+"  "+target.name+"\n")
    shutil.copyfile(target,OUT/target.name)
    print(len(selected),finishes,sha256(buf).hexdigest())

if __name__=="__main__":
    assert __debug__
    ap=ArgumentParser()
    ap.add_argument("block",type=int,choices=[1,2,3])
    archive(ap.parse_args().block)
