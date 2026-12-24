"""Count every WordPiece before truncation, across a permutation-invariant multiset of cells."""
from argparse import ArgumentParser
from functools import lru_cache
from pathlib import Path

from states.contrast import blocks
from states.scope import both
from study.summary import write_csv
from .reader import load_keys,model_path


def collect(inputs,root,dest):
    from transformers import TapasTokenizer
    paths=[model_path(root,m)for m in ("sqa","wiki")]
    tok=TapasTokenizer.from_pretrained(paths[0],local_files_only=True)
    assert tok.cell_trim_length==-1 and not tok.strip_column_names

    @lru_cache(maxsize=100000)
    def cost(s):
        return len(tok.tokenize(s))

    def size(t):
        return 2+sum(cost(x)for x in t["header"])+sum(cost(x)for row in t["rows"]for x in row)

    for split in ("test","dev"):
        out=[]
        for k,t in load_keys(inputs,split):
            n=size(t)
            a,b=[n+cost(x)for x in t["questions"]]
            out.append(dict(uid=k["uid"],length0=a,length1=b,compact=int(max(a,b)<=512 and len(t["rows"])<64)))
        write_csv(dest/(split+"-lengths.csv"),out)
        print(split,len(out),sum(x["compact"]for x in out),flush=True)
    tables,data=blocks("test")
    out=[]
    for b in data:
        t=tables[b["table"]]
        n=size(t)
        for s in (0,1):
            length=n+max(cost(y["question"])for r,u,_,_,_ in both(t,b,[s])for y in (r,u))
            out.append(dict(uid=b["uid"],style=s,length=length,compact=int(length<=512 and len(t["rows"])<64)))
    write_csv(dest/"context-lengths.csv",out)
    print("follow-ups",len(out),sum(x["compact"]for x in out))


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    for k in ("inputs","models","dest"):
        p.add_argument(k,type=Path)
    a=p.parse_args()
    collect(a.inputs,a.models,a.dest)
