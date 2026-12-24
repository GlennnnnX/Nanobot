"""Recover the highest-probability cell on threshold failures with frozen TAPAS inputs."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from dialogue.model import engine
from history import cross,reader as archived
from history.source import OUT as HIST
from states.archive import encode,read,save
from . import future
from .challenge import entries
from .limits import TABLE
from .reader import load_keys,model_path,READERS
from .reorder import layouts
from .reversal import reversed_tables
from .source import OUT

PARTS=("original","extra","future","flip")
DEST=OUT/"top"


def field(s,r,part):
    if s=="archive":
        assert part in ("original","hybrid")
        return HIST/((r if part=="original"else "cross-"+r)+".jsonl.gz")
    assert part in PARTS
    return OUT/(s+"-"+r+("-"+part if part!="original"else "")+".jsonl.gz")


def inputs(home,s,part):
    if s=="archive":
        pairs=archived.sources(home)if part=="original"else cross.pairs(home)
        for k,t in pairs:
            yield k,t,archived.layouts(k,t["tables"])
        return
    data=entries(s,home,107)if part=="extra"else future.entries(s,home)if part=="future"else load_keys(home,s)
    for k,t in data:
        rows=t["rows"]
        v=dict(future.views(k,rows))if part=="future"else reversed_tables(k,rows)if part=="flip"else layouts(k,rows)
        yield k,t,v


def changed(x):
    return [(j,z)for j,z in enumerate(x["predictions"]+x.get("permutations",[]))if len(z["cells"])!=1]


def recover(infer,tables,prob,t,views,x):
    changes=[]
    for j,z in changed(x):
        v=z["view"]
        name=x["uid"]+"-"+str(j)
        rows=views[v]
        tables[name]=dict(header=t["header"],rows=rows)
        index=list(range(len(rows)))
        if z.get("layout")=="sorted":
            index.sort(key=rows.__getitem__)
        pred,n,tokens=infer(name,tuple(index),t["questions"][z["q"]],frozenset())
        assert tokens==z["tokens"]and n==z.get("seen",n)==len(prob)
        assert list(map(list,pred))==z["cells"]
        top=max(prob.values(),default=None)
        ties=sorted((i,c)for (c,i),p in prob.items()if p==top)
        cell=[[index[ties[0][0]],ties[0][1]]]if ties else []
        changes.append(dict(index=j,previous=len(pred),visible=n,prob=top,ties=len(ties),cells=cell))
        prob.clear()
        tables.clear()
    return changes


def collect(home,root,dest,s,r,parts):
    from transformers import TapasTokenizer
    tables,prob={},{}
    infer=engine(model_path(root,r),tables)
    start=monotonic()
    original=TapasTokenizer._get_mean_cell_probs
    def capture(tok,*a,**kw):
        data=original(tok,*a,**kw)
        assert not prob
        prob.update({k:float(p)for k,p in data.items()})
        return data
    for part in parts:
        src=field(s,r,part)
        folder=dest/src.name
        folder.mkdir(exist_ok=True,parents=True)
        n=0
        with patch.object(TapasTokenizer,"_get_mean_cell_probs",capture):
            for i,((k,t,views),x)in enumerate(zip(inputs(home,s,part),read(src),strict=True),1):
                assert k["uid"]==x["uid"]
                if k.get("table")==TABLE or not changed(x):
                    continue
                file=folder/(x["uid"]+".json")
                if file.exists():
                    continue
                records=recover(infer,tables,prob,t,views,x)
                tmp=file.with_suffix(".part")
                tmp.write_text(encode(dict(uid=x["uid"],changes=records)))
                tmp.replace(file)
                n+=len(records)
                if n//200!=(n-len(records))//200:
                    print(s,r,part,i,n,round(monotonic()-start,1),flush=True)
        print(s,r,part,i,n,round(monotonic()-start,1),"complete",flush=True)


def apply(src,folder=None):
    delta=iter(read(DEST/src.name))if folder is None else None
    overflow=json.loads((OUT/"limits.json").read_text())["uid"]
    for x in read(src):
        todo=changed(x)
        if overflow==x["uid"]or any(p.get("peak",0)>=256 for p in x["predictions"]):
            assert all(not p["cells"]for _,p in todo)and len(todo)==len(x["predictions"])+len(x.get("permutations",[]))
            todo=[]
        if todo:
            row=next(delta)if delta else json.loads((folder/src.name/(x["uid"]+".json")).read_text())
            assert x["uid"]==row["uid"]
            for (j,z),q in zip(todo,row["changes"],strict=True):
                before=z["cells"]
                p=q["prob"]
                m=q["visible"]
                assert q["index"]==j and len(before)==q["previous"]and m==z.get("seen",m)
                if m:
                    assert 0<=p<=1 and 0<q["ties"]<=m and len(q["cells"])==1
                    assert bool(before)==(p>0.5)and (not before or q["cells"][0]in before)
                else:
                    assert not q["cells"]and not q["ties"]and p is None
                z["cells"]=q["cells"]
            if folder is not None:
                yield row
        if folder is None:
            yield x
    assert delta is None or next(delta,None)is None


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("home",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("split",choices=("test","dev","archive"))
    p.add_argument("reader",choices=READERS)
    p.add_argument("parts",nargs="+",choices=(*PARTS,"hybrid"))
    p.add_argument("--models",type=Path)
    a=p.parse_args()
    if a.models:
        collect(a.home,a.models,a.dest,a.split,a.reader,a.parts)
    else:
        for name in a.parts:
            path=field(a.split,a.reader,name)
            obs=list(apply(path,a.dest))
            save(DEST/path.name,obs)
            print(a.split,a.reader,name,len(obs),sum(len(z["changes"])for z in obs))
