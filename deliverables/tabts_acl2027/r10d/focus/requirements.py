"""Check whether the field omitted from a report body affects input choice or answer rows."""
from collections import Counter,defaultdict
from itertools import combinations
from zipfile import ZipFile
import json
from classic.t4.minimum import disjoint
from triage.readers import save
from .score import records,ROOT

def run():
    data,_,_,_=records()
    bodies=defaultdict(lambda:defaultdict(dict))
    packets={}
    for x,p,y in data.values():
        if x["order"]:continue
        clause,hist,body=p["prompt"].split(". ",2)
        key=p["source"],body
        tag=x["policy"]
        pkt=dict(p,prompt=body)
        assert packets.setdefault((key,tag),pkt)==pkt
        choices=bodies[key][tag]
        target,ids=choices.setdefault(clause,(set(y),set()))
        assert target==y
        ids.add(x["endpoint"])
    assert len(bodies)==47 and len(packets)==75
    snapshots=defaultdict(dict)
    with ZipFile(ROOT/"output/Classic400-v5.0-controller-local.zip")as z:
        for file in sorted(z.namelist()):
            if not file.startswith("panels/")or not file.endswith(".json"):continue
            p=json.loads(z.read(file))
            zero={v["id"]:v["answer"]for v in p["points"]if not v["changes"]}
            assert len(zero)==sum(not v["changes"]for v in p["points"])
            snapshots[p["source"]][file]=zero
    rows=[]
    examples=[]
    for j,((src,body),arms)in enumerate(sorted(bodies.items())):
        panels=snapshots[src]
        assert len(panels)==13
        for tag,choices in sorted(arms.items()):
            info=dict(body=j,source=src,policy=tag)
            ids=[]
            needs=[]
            for _,(target,versions)in sorted(choices.items()):
                i=min(versions)
                assert all(v[i]==v[k] for k in versions for v in panels.values())
                ids.append(i)
                needs.append(target)
            same=set(panels)
            filled=set(panels)
            for i,k in combinations(ids,2):
                hits=[f for f,v in panels.items()if disjoint(v[i],v[k])]
                positive=[f for f in hits if panels[f][i] and panels[f][k]]
                same.intersection_update(hits)
                filled.intersection_update(positive)
                examples.append(dict(**info,a=i,b=k,changes=int(needs[ids.index(i)]!=needs[ids.index(k)]),
                    n=len(hits),nonempty=len(positive),first=next(iter(hits),""),first_nonempty=next(iter(positive),"")))
            union=set.union(*needs)
            rows.append(dict(**info,ids=" ".join(ids),choices=len(ids),distinct=len({tuple(sorted(t))for t in needs}),
                union=" ".join(sorted(union)),size=len(union),smallest=min(map(len,needs)),largest=max(map(len,needs)),
                simultaneous=len(same),nonempty=len(filled),witness=min(same,default=""),positive=min(filled,default="")))
    choices=defaultdict(set)
    for r in rows:
        choices[r["body"]].add((r["size"]-r["smallest"],r["size"]-r["largest"],r["distinct"]))
    assert all(len(v)==1 for v in choices.values())
    print("Bodies by overhead",Counter(next(iter(v))for v in choices.values()))
    # The paper example uses the practice database. Rows are not stored in score order.
    high=[]
    for f,v in snapshots["rel-stack"].items():
        top=[]
        for i in ("q375","q376","q377"):
            ans=sorted(v[i],key=lambda x:-x["anomaly_score"])
            assert ans[0]["anomaly_score"]>ans[1]["anomaly_score"]
            top.append(ans[0]["month"])
        high.append(len(set(top))==3)
        if f=="panels/historical-11-rel-stack.json":print("Practice q375-377",top)
    print("All peak months distinct",sum(high),"of",len(high))
    path=ROOT/"results/reading68"
    path.mkdir(parents=True,exist_ok=True)
    save(path/"fields.csv",rows)
    save(path/"alternatives.csv",examples)
    print("Forms",len(rows),Counter((v["source"],v["distinct"])for v in rows))
    print("Pairs",len(examples),Counter((v["changes"],v["n"]>0,v["nonempty"]>0)for v in examples))
    print("Simultaneous",Counter((v["simultaneous"]>0,v["nonempty"]>0)for v in rows))
    print("More than smallest or largest",sum(v["size"]>v["smallest"]for v in rows),sum(v["size"]>v["largest"]for v in rows))

if __name__=="__main__":
    assert __debug__
    run()
