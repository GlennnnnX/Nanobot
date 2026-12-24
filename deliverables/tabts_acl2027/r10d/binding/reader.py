"""Two pinned Small cell readers with identical prediction and layout interfaces."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from time import monotonic
import json

from dialogue.model import checkpoint,engine
from .source import forms,target,digest,norm
from states.archive import encode,read,save

READERS=("sqa","wiki")
HERE=Path(__file__).resolve().parent


def load_keys(root,split):
    seen=set()
    for k,t in zip(read(root/(split+"-keys.jsonl.gz")),read(root/(split+"-inputs.jsonl.gz")),strict=True):
        assert t["uid"]==k["uid"]not in seen and k["split"]==split
        assert k["input"]==digest([t["header"],t["rows"],t["questions"]])
        seen.add(k["uid"])
        yield k,t
    assert len(seen)==dict(train=4361,dev=630,test=1193)[split]


def lexical(t,rows,q):
    text=norm(q)
    tokens=set(text.split())
    def relevance(s):
        field=norm(s)
        words=set(field.split())
        return (int(bool(field and " "+field+" "in " "+text+" ")),len(words&tokens),-len(words-tokens))
    j=max(range(len(t["header"])),key=lambda j:relevance(t["header"][j]))
    def key(i):
        return tuple(sorted((relevance(x)for c,x in enumerate(rows[i])if c!=j),reverse=True))
    i=max(range(len(rows)),key=key)
    return [[i,j]]


def model_path(root,reader):
    if reader=="sqa":
        return checkpoint(root/"grounding","small")
    assert reader=="wiki"
    m=root/"binding"
    expected={f:h for h,f in map(str.split,(HERE/"models.sha256").read_text().splitlines())}
    path=m/"wikisql-small"
    assert set(expected)=={p.relative_to(m).as_posix()for p in path.iterdir()if p.is_file()}
    assert all(sha256((m/f).read_bytes()).hexdigest()==h for f,h in expected.items())
    return path


def jobs(k,t):
    for view,rows in forms(t["rows"],k).items():
        for q in range(2):
            for layout in (("display",)if view.startswith("move")else ("display","sorted")):
                order=list(range(len(rows)))
                if layout=="sorted":
                    order.sort(key=rows.__getitem__)
                yield view,q,layout,order


def compute(tokenizer,infer,forms_by_id,k,t):
    from dialogue.replace import lengths
    data=[]
    for view,q,layout,o in jobs(k,t):
        table=forms_by_id[view]
        text=t["questions"][q]
        cells,seen,tokens=infer(view,tuple(o),text,frozenset())
        r,j=target(k,view,q)
        if seen==len(o)*len(t["header"]):
            visible=True
        else:
            x=dict(header=t["header"],rows=[table["rows"][i]for i in o])
            sizes=lengths(tokenizer,x,text)
            assert len(sizes)==seen
            visible=bool(sizes[o.index(r),j])
        data.append(dict(view=view,q=q,layout=layout,cells=cells,seen=seen,tokens=tokens,visible=int(visible)))
    assert len(data)==16
    return dict(uid=k["uid"],predictions=data)


def run(work,inputs,split,reader,dest):
    from transformers import TapasTokenizer
    path=model_path(work,reader)
    tok=TapasTokenizer.from_pretrained(path,local_files_only=True)
    tables={}
    infer=engine(path,tables)
    folder=dest/(split+"-"+reader)
    folder.mkdir(parents=True,exist_ok=True)
    start=monotonic()
    for n,(k,t)in enumerate(load_keys(inputs,split),1):
        f=folder/(k["uid"]+".json")
        if f.exists():
            continue
        # The engine caches by table ID, so use a unique ID for every edited table.
        versions=forms(t["rows"],k)
        ids={v:k["uid"]+"-"+v for v in versions}
        local={v:dict(header=t["header"],rows=r)for v,r in versions.items()}
        tables.update({ids[v]:x for v,x in local.items()})
        def call(view,order,text,prior):
            return infer(ids[view],order,text,prior)
        result=compute(tok,call,local,k,t)
        tables.clear()
        tmp=f.with_suffix(".new")
        tmp.write_text(encode(result))
        tmp.replace(f)
        if n%25==0:
            print(reader,split,n,round(monotonic()-start,1),flush=True)
    print(reader,split,"done",n,round(monotonic()-start,1))


def pack(inputs,split,reader,dest):
    def cases():
        for k,t in load_keys(inputs,split):
            if reader=="lexical":
                data=[]
                for view,rows in forms(t["rows"],k).items():
                    for q in range(2):
                        data.append(dict(view=view,q=q,layout="display",cells=lexical(t,rows,t["questions"][q]),
                                         seen=len(rows)*len(t["header"]),tokens=0,visible=1))
                yield dict(uid=k["uid"],predictions=data)
            else:
                f=dest/(split+"-"+reader)/(k["uid"]+".json")
                r=json.loads(f.read_text())
                assert r["uid"]==k["uid"]and len(r["predictions"])==16
                yield r
    save(dest/(split+"-"+reader+".jsonl.gz"),cases())


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("inputs",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("split",choices=["test","dev"])
    p.add_argument("reader",choices=[*READERS,"lexical"])
    p.add_argument("--models",type=Path)
    args=p.parse_args()
    if args.models:
        run(args.models,args.inputs,args.split,args.reader,args.dest)
    else:
        pack(args.inputs,args.split,args.reader,args.dest)
