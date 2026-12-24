"""Break down changes in a pair's order without comparing different predictions."""
from collections import Counter
from itertools import combinations
from statistics import fmean
from triage.design import FIXED,labels
from triage.readers import save
from .rank_metrics import OUT,by,load,rate,f1

def sign(v):return int(v>1e-12)-int(v< -1e-12)

def count(group,pair,keys):
    systems={k:{r["id"]:r for r in group if r["model"]==k} for k in pair}
    a,b=pair
    assert len(systems[a])==400 and systems[a].keys()==systems[b].keys()
    rows=[]
    for i,x in systems[a].items():
        y=systems[b][i]
        assert all(x[k]==y[k] for k in ("source","family","sql","catalog"))
        delta={k:float(x[k])-float(y[k]) for k in ("named","planned","declared","least","cover","capacity",
                         "required_hits","extra_named_hits","irrelevant")}
        assert sum(delta[k] for k in ("required_hits","extra_named_hits","irrelevant"))==0
        rows.append(dict(id=i,source=x["source"],sql=x["sql"],**delta))
    for name in ("named","planned","declared"):
        for subset,part in [("all",rows)]+[(k[0],v) for k,v in by(rows,"source").items()]:
            cells=Counter((sign(x[name]),sign(x["least"])) for x in part)
            gain=rate(part,"least","sql")-rate(part,name,"sql")
            def step(x,y):
                if x==0:return "broken"
                if y==0:return "erased"
                return "flipped" if x*y<0 else "magnitude"
            blocks=by(part,"sql")
            effects={j:fmean(fmean((x["least"]-x[name]) if step(sign(x[name]),sign(x["least"]))==j else 0
                        for x in rs) for rs in blocks.values()) for j in ("broken","erased","flipped","magnitude")}
            assert abs(sum(effects.values())-gain)<1e-12
            tag={1:"W",-1:"L",0:"T"}
            yield dict(**keys,a=a,other=b,ref=name,domain=subset,n=len(part),programs=len(blocks),
                 **{tag[k]+tag[h]:cells[k,h] for k in tag for h in tag},
                 initial=rate(part,name,"sql"),final=rate(part,"least","sql"),**effects,
                 **{k:rate(part,k,"sql") for k in ("cover","capacity","required_hits","extra_named_hits","irrelevant")})

def main():
    data=load(OUT/"selection.csv")
    meta=labels()
    for r in data:
        x=meta[r["id"]]
        p=set(r["selected"].split())
        for k,j in (("named","named"),("least","kept")):
            assert abs(f1(p,set(x[j]))-float(r[k]))<1e-12
        r["declared"]=f1(p,set(x["declared"]))
    rows=[]
    for (edition,slots),group in by(data,"edition","slots").items():
        for pair in combinations(FIXED,2):
            rows.extend(count(group,pair,dict(edition=edition,slots=slots)))
    save(OUT/"attribution.csv",rows)
    print("Matched pairs",len(rows))

if __name__=="__main__":main()
