"""Insert a fixed note on delivery on either side of every unchanged Spider request."""
from pathlib import Path
from zipfile import ZipFile
import sys,json
from .readers import save
from .cross_catalog import OUT,FIXED,read,matrix,external,predict,groups,report

def make(d):
    note,=[r[2:]for r in Path(__file__).with_suffix(".md").read_text().splitlines()if r.startswith("> ")]
    assert len(note.split())==114
    with ZipFile(d/"queries.zip")as z:
        cases=list(map(json.loads,z.read("requests.jsonl").splitlines()))
        for side in ("before","after"):
            folder=d/side
            folder.mkdir(exist_ok=True)
            with ZipFile(folder/"queries.zip","w")as w:
                rows=[]
                for q in cases:
                    v=[note,q["prompt"]]
                    if side=="after":v.reverse()
                    rows.append(json.dumps(dict(q,prompt="\n\n".join(v)))+"\n")
                w.writestr("requests.jsonl","".join(rows))
                for k in ("schema.json","flags.json"):w.writestr(k,z.read(k))

def run():
    base={(r["id"],r["system"]):r for r in read(OUT/"proposals.csv")if r["source"]=="spider"and r["system"]in FIXED}
    scores=[]
    changed=[]
    for side in ("before","after"):
        batch=[r for r in predict("spider",matrix(external(side+".csv")),{})if r["system"]in FIXED]
        for method,items in groups(batch,"system").items():
            plus=minus=switch=0
            for r in items:
                prev=base[r["id"],method]
                delta=r["kept_exact"]-int(prev["kept_exact"])
                plus+=int(delta>0)
                minus+=int(delta<0)
                switch+=int(r["pred"]!=prev["pred"])
                changed.append(dict(side=side,**r,original=prev["pred"],delta=delta))
            row=next(report(items))
            scores.append(dict(side=side,wins=plus,losses=minus,changed=switch,**row))
            print(side,method,row["kept_exact"],plus,minus,switch,round(row["macro_kept_exact"],3))
    assert len(changed)==2*len(base)==2592
    save(OUT/"notice.csv",scores)
    save(OUT/"notice-items.csv",changed)

if __name__=="__main__":
    if len(sys.argv)==2:make(Path(sys.argv[1]))
    else:run()
