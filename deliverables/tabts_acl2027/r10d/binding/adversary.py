"""Create the hidden-answer language check and verify independent reviewer decisions."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path

from states.archive import read,encode
from study.summary import write_csv
from task.cli import read as lines
from .reader import load_keys
from .reorder import layouts,gold
from .source import OUT,digest

LABELS=("clear","ambiguous","broken","unsure")


def select():
    keys=read(OUT/"test-keys.jsonl.gz")
    for i,k in enumerate(sorted(keys,key=lambda z:digest(["adversary",311,z["uid"]]))[:72]):
        z=k["uid"]
        q=int(digest(["questions",61,z])[-1],16)%2
        j=int(digest(["presentation",11,z])[-1],16)%2
        yield f"T{i+1:02d}",k,j,(q,1-q)


def export(data,folder):
    wanted={k["uid"]for i,k,j,r in select()}
    x={k["uid"]:t for k,t in load_keys(data,"test")if k["uid"]in wanted}
    folder.mkdir(parents=True,exist_ok=False)
    for i,k,j,order in select():
        t=x[k["uid"]]
        view=layouts(k,t["rows"])["move"+str(j)]
        with (folder/(i+".txt")).open("x")as f:
            f.write(i+"\n")
            for label,u in zip(("a","b"),order):
                f.write(label+" "+t["questions"][u]+"\n")
            f.write("Columns  "+encode(dict(enumerate(t["header"]))))
            for n,row in enumerate(view):
                f.write(str(n)+"  "+encode(row))


def check(who,home):
    records={}
    requests={i+a for i,k,j,q in select() for a in "ab"}
    for v in lines(home/(who+".jsonl")):
        assert set(v)=={"id","r","c","label","why"}and v["label"]in LABELS
        assert v["id"]in requests and v["id"]not in records
        assert type(v["why"])==str and v["why"].strip()
        records[v["id"]]=v
    assert records.keys()==requests
    for i,k,j,q in select():
        view="move"+str(j)
        matrix=layouts(k,k["ranks"])[view]
        for label,u in zip(("a","b"),q):
            x=records[i+label]
            a,b=x["r"],x["c"]
            assert (a is b is None)or (type(a)==type(b)==int and 0<=a<len(matrix)and 0<=b<len(matrix[0]))
            assert a is not None or x["label"]!="clear"
            r,c=gold(k,view,u)
            yield dict(id=i+label,uid=k["uid"],role="affected"if j==u else "stable",
                       reviewer=who,label=x["label"],r=a,c=b,cell=int((a,b)==(r,c)),
                       value=int(a is not None and matrix[a][b]==matrix[r][c]),clear=int(x["label"]=="clear"))


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--export",type=Path)
    p.add_argument("--inputs",type=Path)
    p.add_argument("--review",type=Path)
    args=p.parse_args()
    if args.export:
        export(args.inputs,args.export)
    elif args.review:
        reviews=[list(check(w,args.review))for w in ("A","B")]
        for x in reviews:
            print(Counter((z["label"],z["cell"])for z in x))
        write_csv(OUT/"adversary.csv",reviews[0]+reviews[1])
