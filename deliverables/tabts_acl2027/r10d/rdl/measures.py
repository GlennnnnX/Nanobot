"""Fixed decisions, released scores and common-completion intervals for external queries."""
from collections import defaultdict
from hashlib import sha256
from itertools import combinations,product
from pathlib import Path
from statistics import fmean
import sys
from .source import DOMAINS,read,save
from .evidence import groups

PLAIN=("names_bm25","names_bge","names_e5","names_cross","hash")
RICH=("context_bm25","context_bge","context_e5")
BUDGETS=(1,2,3,4,"named","oracle")
POLICIES=("deletion","either","safe_both")
REPORT=("primary_f1","variants_f1","mean_f1","primary_cover","variants_cover","mean_cover","all_cover","mixed")
GAPS=("primary_f1","mean_f1","primary_cover","mean_cover","all_cover")

def rankings(folder):
    feats=defaultdict(dict)
    for r in read(folder/"features.csv"):
        assert r["table"] not in feats[r["id"]]
        feats[r["id"]][r["table"]]=r
    assert len(feats)==1616 and sum(map(len,feats.values()))==21392
    by=defaultdict(lambda:defaultdict(list))
    for tag,ts in feats.items():
        key,num=tag.split("/")
        db,={v["db"] for v in ts.values()}
        assert db in DOMAINS and key.startswith(db+"-")
        tie={t:sha256(f"fixed-232/{db}/{t}".encode()).hexdigest() for t in ts}
        for name in PLAIN+RICH:
            rank=sorted(ts,key=lambda t:(0 if name=="hash" else -round(float(ts[t][name]),12),tie[t]))
            assert int(num)==len(by[key][name])
            by[key][name].append(rank)
    assert len(by)==404
    return by

def score(lists,budget,target):
    selections=[frozenset(v[:budget]) for v in lists]
    f=[2*len(target&s)/(len(target)+len(s)) if s or target else 1 for s in selections]
    c=[int(target<=s) for s in selections]
    assert len(c)==4
    return dict(zip(REPORT,(f[0],fmean(f[1:]),fmean(f),c[0],fmean(c[1:]),fmean(c),
                     int(all(c)),int(any(c) and not all(c))),strict=True),
                fixed_set=int(len(set(selections))==1),distinct=len(set(selections)))

def completions(lo,hi):
    assert lo<=hi
    rest=sorted(hi-lo)
    for bits in product((0,1),repeat=len(rest)):
        yield lo|{t for t,b in zip(rest,bits) if b}

def query(r,ranks,budget):
    upper=set(r["named"].split())
    assert all(upper<=set(x) for lists in ranks.values() for x in lists)
    scores={}
    for target in completions(set(r["deletion"].split())&set(r["safe_both"].split()),upper):
        k={"named":len(upper),"oracle":len(target)}.get(budget,budget)
        scores[frozenset(target)]={m:score(lists,k,target) for m,lists in ranks.items()}
    assert len({v["hash"]["fixed_set"] for v in scores.values()})==1 and scores[frozenset(upper)]["hash"]["fixed_set"]==1
    systems={}
    gaps={}
    pairs=list(combinations(PLAIN,2))+list(zip(RICH,PLAIN[:3]))
    for p in POLICIES:
        lower=set(r[p].split())
        rows=[scores[frozenset(y)] for y in completions(lower,upper)]
        assert rows[-1]==scores[frozenset(upper)]
        for m in PLAIN+RICH:
            for field in REPORT:
                vals=[s[m][field] for s in rows]
                systems[p,m,field]=(vals[-1],min(vals),max(vals))
        for m1,m2 in pairs:
            for field in GAPS:
                vals=[s[m1][field]-s[m2][field] for s in rows]
                gaps[p,m1,m2,field]=(vals[-1],min(vals),max(vals))
        for m in PLAIN+RICH:
            for field in ("f1","cover"):
                vals=[s[m]["primary_"+field]-s[m]["variants_"+field] for s in rows]
                gaps[p,m,m,"primary_minus_variants_"+field]=(vals[-1],min(vals),max(vals))
    return systems,gaps,scores[frozenset(upper)]

def run(folder):
    labels=read(folder/"lower.csv")
    base={r["id"]:r for r in read(folder/"base.csv")}
    ranks=rankings(folder)
    assert set(ranks)==base.keys()=={r["id"] for r in labels}
    checks=list(groups(labels))+[("nonempty",[r for r in labels if base[r["id"]]["rows"] not in ("0","")])]
    for p in POLICIES:checks.append(("known_"+p,[r for r in labels if r[p]==r["named"]]))
    systems,contrasts,detail=[],[],[]
    for b in BUDGETS:
        pieces={r["id"]:query(r,ranks[r["id"]],b) for r in labels}
        for r in labels:
            for m,vals in pieces[r["id"]][2].items():
                detail.append(dict(id=r["id"],db=r["db"],b=b,method=m,**vals))
        for group,subset in checks:
            if group!="all" and b!=3:continue
            part=[pieces[r["id"]] for r in subset]
            for index,dest in enumerate((systems,contrasts)):
                for key in part[0][index]:
                    policy,*methods,field=key
                    if group.startswith("known_") and "known_"+policy!=group:continue
                    ref,lo,hi=map(fmean,zip(*(x[index][key] for x in part)))
                    assert lo<=ref+1e-12 and ref<=hi+1e-12
                    if group.startswith("known_"):assert abs(hi-lo)<1e-12
                    dest.append(dict(group=group,n=len(part),b=b,policy=policy,method=methods[0],
                        against=methods[1] if index else "",metric=field,named=round(ref,10),
                        low=round(lo,10),high=round(hi,10)))
        print("scored",b,len(pieces))
    save(folder/"named.csv",detail)
    save(folder/"methods.csv",systems)
    save(folder/"contrasts.csv",contrasts)

if __name__=="__main__":run(Path(sys.argv[1]))
