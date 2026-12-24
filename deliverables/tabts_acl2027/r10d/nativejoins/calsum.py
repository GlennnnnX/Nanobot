"""Recompute program counts, explicitly separating calendar effects and parent elisions."""
from collections import Counter,defaultdict
import csv
from .check import OUT,save

def load(name):
    with (OUT/("calendar-"+name+".csv")).open()as f:return list(csv.DictReader(f))

def key(x):return x["split"],x["db"],x["sql"]

def run():
    raw,tests,drops=[load(k)for k in ("inventory","dates","coverage")]
    for k,n in (("train",6601),("dev",1534)):
        assert sorted(int(r["id"])for r in raw if r["split"]==k)==list(range(n))
    field={key(t)for t in tests if t["kind"]in ("day","year")}
    changes={key(t)for t in tests if t["changed"]=="1"}
    assert all(t["status"]=="ok"for t in tests if int(t["n"]))
    primary={key(x)for x in raw if x["eligible"]=="1"}
    assert {key(t)for t in tests+drops}<=primary
    forms=defaultdict(set)
    for t in drops:
        assert t["status"]=="ok"
        forms[(key(t),t["parent"],t["substitution"],t["edit"])].add(t["changed"])
    assert all(len(v)==1 for v in forms.values())
    sums=[]
    matches=[]
    for split in ("dev","train"):
        g=[x for x in raw if x["split"]==split]
        def add(stage,cases):
            sums.append(dict(split=split,stage=stage,items=len(cases),
                programs=len({key(r)for r in cases}),databases=len({r["db"]for r in cases})))
        add("all",g)
        cue=[x for x in g if x["cue"]=="1"]
        add("cue",cue)
        for status in sorted({r["status"]for r in cue}):add(status,[x for x in cue if x["status"]==status])
        selected=[x for x in g if x["eligible"]=="1"]
        for x in selected:
            assert x["cue"]=="1"and x["limited"]=="0"and x["health"]=="ok"
            assert x["status"]=="ok"and int(x["tables"])>1
        add("eligible",selected)
        add("rotated",[x for x in selected if key(x)in field])
        add("changed",[x for x in selected if key(x)in changes])
        for sub,title in (("0","strict"),("1","substitution")):
            base={k for k,p,t,e in forms if t==sub}
            for edit in ("fifth","all"):
                shifted={k for (k,p,t,e),v in forms.items()if t==sub and e==edit and v=={"1"}}
                add(title+"-"+edit,[x for x in selected if key(x)in shifted])
                if edit=="all":assert shifted==base
            add(title+"-also-date",[x for x in selected if key(x)in shifted&changes])
            for x in selected:
                k=key(x)
                if k in shifted&changes:
                    ds=sorted({t["table"]+"."+t["field"]for t in tests if key(t)==k and t["changed"]=="1"})
                    parents={p for j,p,t,e in forms if j==k and t==sub}
                    for p in sorted(parents):
                        matches.append(dict(split=split,id=x["id"],db=x["db"],fields=" ".join(ds),
                            parent=p,type=title,fifth=next(iter(forms[k,p,sub,"fifth"]))))
    print("Calendar and coverage intersections",[(v["split"],v["id"])for v in matches])
    save(OUT/"calendar-summary.csv",sums)
    save(OUT/"calendar-intersections.csv",matches)

if __name__=="__main__":run()
