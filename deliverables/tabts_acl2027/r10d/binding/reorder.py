"""Reorder an unmodified relation, using the exact row motion applied to the edited one."""
from argparse import ArgumentParser
from pathlib import Path
from time import monotonic

from dialogue.model import engine
from dialogue.replace import lengths
from states.archive import save
from .reader import model_path,load_keys,lexical,READERS
from .source import forms,target,VIEWS

ALL=VIEWS+("order0","order1")


def layouts(k,x):
    out=forms(x,k)
    a,b,c=k["positions"]
    for j,r in enumerate((a,b)):
        t=list(x)
        t[r],t[c]=t[c],t[r]
        out["order"+str(j)]=t
    return out


def gold(k,v,q):
    return target(k,v.replace("order","move"),q)


def collect(home,split,reader,root):
    memory={}
    if reader!="lexical":
        from transformers import TapasTokenizer
        path=model_path(root,reader)
        tok=TapasTokenizer.from_pretrained(path,local_files_only=True)
        infer=engine(path,memory)
    start=monotonic()
    for n,(k,t)in enumerate(load_keys(home,split),1):
        preds=[]
        memory[k["uid"]]=t
        layouts_here=layouts(k,t["rows"])
        for j in range(2):
            v="order"+str(j)
            rows=layouts_here[v]
            displayed=dict(header=t["header"],rows=rows)
            a,c=k["positions"][j],k["positions"][2]
            order=list(range(len(rows)))
            order[a],order[c]=c,a
            assert [t["rows"][r]for r in order]==rows
            for q,text in enumerate(t["questions"]):
                total=len(rows)*len(t["header"])
                if reader=="lexical":
                    cells=lexical(t,rows,text)
                    seen,tokens,visible=total,0,1
                else:
                    x,seen,tokens=infer(k["uid"],tuple(order),text,frozenset())
                    cells=sorted([order[r],col]for r,col in x)
                    visible=1
                    if seen<total:
                        counts=lengths(tok,displayed,text)
                        assert len(counts)==seen
                        visible=int(bool(counts[tuple(gold(k,v,q))]))
                preds.append(dict(view=v,q=q,cells=cells,seen=seen,tokens=tokens,visible=visible))
        memory.clear()
        if n%100==0:
            print(reader,split,n,round(monotonic()-start,1),flush=True)
        yield dict(uid=k["uid"],predictions=preds)


if __name__=="__main__":
    p=ArgumentParser()
    p.add_argument("inputs",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("split",choices=("dev","test"))
    p.add_argument("reader",choices=(*READERS,"lexical"))
    p.add_argument("--models",type=Path)
    a=p.parse_args()
    data=list(collect(a.inputs,a.split,a.reader,a.models))
    save(a.dest/(a.split+"-"+a.reader+"-order.jsonl.gz"),data)
