"""Conservative sensitivity to alternative readings and incomplete proof disclosure."""
from collections import defaultdict
from fractions import Fraction
from hashlib import sha256
from itertools import combinations
from triage.interval import gap,extremes
from triage.missing import FIXED,ROOT,compatible,programs,save
from .rank_metrics import load,OUT

DISPUTED={"q036","q285","q286","q359","q364"}

def checked(pairs,lower,upper):
    values=[gap(pairs,v) for v in compatible(upper,lower)]
    bounds=extremes(pairs,lower,upper)
    assert bounds==(min(values),max(values))
    return bounds

def minimum(margin,changes,certify):
    # All losses (or gains for disclosure) are additive across distinct groups.
    for i,x in enumerate(sorted(changes,reverse=True)):
        if (margin>0 if certify else margin<=0):return i
        margin+=x if certify else -x
    assert margin>0 if certify else margin<=0
    return len(changes)

def meta():
    labels={}
    ids=defaultdict(set)
    for r in load(OUT/"selection.csv"):
        h=sha256(f'missing-v1/{r["source"]}/{r["sql"]}'.encode()).hexdigest()
        labels.setdefault(h,(r["source"],r["family"]))
        assert labels[h]==(r["source"],r["family"])
        ids[h].add(r["id"])
    disputed={h for h,v in ids.items() if DISPUTED&v}
    assert len(disputed)==4 and len(labels)==383
    return labels,disputed

def fragility(pairs,upper):
    common=checked(pairs,set(),upper)
    separate=[checked([pair],set(),upper) for pair in pairs]
    return dict(shared=common,independent=tuple(sum(col)/len(col) for col in zip(*separate)))

def main():
    groups,disputed=meta()
    data=list(programs("core"))
    assert {t[0] for t in data}==groups.keys()
    n=len(data)
    rows,disclosures=[],[]
    for a,b in combinations(range(len(FIXED)),2):
        changes={s:{} for s in ("least","named")}
        bounds={s:{} for s in ("catalog","named")}
        evidence={s:{} for s in ("none","star","all")}
        for tag,u,k,l,orders in data:
            pairs=[(set(x[a][:3]),set(x[b][:3])) for x in orders]
            for label,target in (("least",k),("named",u)):
                changes[label][tag]=gap(pairs,target)
            for domain,upper in (("catalog",set(orders[0][0])),("named",u)):
                bounds[domain][tag]=fragility(pairs,upper)
            for policy,lo in (("none",set()),("star",l),("all",k)):
                evidence[policy][tag]=checked(pairs,lo,u)
        names=dict(a=FIXED[a],other=FIXED[b])
        for label,actual in changes.items():
            net=sum(actual.values())
            assert net
            direction=1 if net>0 else -1
            for domain,limits in bounds.items():
                for style in ("shared","independent"):
                    loss={h:direction*(x-limits[h][style][int(direction<0)]) for h,x in actual.items()}
                    assert min(loss.values())>=0
                    case=dict(**names,reference=label,allowed=domain,group=style,gap=float(net/n),
                              challenged=float((net-direction*sum(loss[k] for k in disputed))/n))
                    for idx,unit in enumerate(("source","operation","program")):
                        costs=defaultdict(Fraction)
                        for h,v in loss.items():costs[h if idx==2 else groups[h][idx]]+=v
                        case[unit]=minimum(abs(net),list(costs.values()),False)
                        case["single_"+unit]=float((net-direction*max(costs.values()))/n)
                    rows.append(case)
        net=sum(changes["least"].values())
        direction=1 if net>0 else -1
        for policy,ranges in evidence.items():
            floor={k:direction*ends[int(direction<0)] for k,ends in ranges.items()}
            gains=[direction*changes["least"][k]-x for k,x in floor.items()]
            assert min(gains)>=0 and sum(floor.values())+sum(gains)==abs(net)
            if net*sum(changes["named"].values())<0:assert sum(floor.values())<0
            disclosures.append(dict(**names,policy=policy,low=float(sum(v[0] for v in ranges.values())/n),
                         high=float(sum(v[1] for v in ranges.values())/n),
                         optimal=minimum(sum(floor.values()),gains,True)))
    for r in load(ROOT/"results/missing/comparisons.csv"):
        if (r["corpus"],r["b"],r["metric"])!=("core","3","f1"):continue
        same=lambda s:s["a"]==r["a"] and s["other"]==r["b_system"]
        x,=[s for s in disclosures if same(s) and s["policy"]==r["evidence"]]
        assert abs(x["low"]-float(r["lower"]))<1e-12 and abs(x["high"]-float(r["upper"]))<1e-12
        assert x["optimal"]<=int(r["width"])
        for s in filter(same,rows):
            assert abs(s["gap"]-float(r["actual" if s["reference"]=="least" else "named"]))<1e-12
    save(OUT/"stability.csv",rows)
    save(OUT/"oracle.csv",disclosures)
    print("verified",len(rows),len(disclosures))
if __name__=="__main__":main()
