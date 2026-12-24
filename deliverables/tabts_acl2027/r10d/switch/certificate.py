"""Infer the two finite targets from row bags and answer values before checking signatures."""
from collections import Counter,defaultdict
from statistics import fmean
import csv,json
from classic.t4.minimum import inputs,recover,normalize,disjoint
from classic.t4.metrics import incompatible
from domain import ROOT,OUT,WORK,ROLES,SEEDS,queries

def observations():
    for src,dirs in ROLES.items():
        for u in dirs:
            for seed in SEEDS:
                p=WORK/"versions"/f"{seed}-{u}.json"
                data=json.loads(p.read_text())
                assert (data["source"],data["seed"],data["directory"])==(src,seed,u)
                names=tuple(data["tables"])
                v=data["worlds"]
                for level in ("full","one","5pct","20pct","50pct","all"):
                    x=v[level]
                    if x["problems"]:raise ValueError(p,level,sorted(x["problems"]))
                    state=tuple(bytes.fromhex(z)for z in x["state"])
                    assert [t for t,l,r in zip(names,v["full"]["state"],x["state"],strict=True)if l!=r]==([u]if level!="full"else [])
                    for i,r in x["answers"].items():
                        yield src,i,u,seed,level,names,state,r,x["rows"],v["full"]["rows"]

def recoveries():
    buckets=defaultdict(dict)
    base=defaultdict(dict)
    names={}
    def add(d,i,t,state,answer,loc):
        assert names.setdefault(i,t)==t
        key=d[i]
        if state in key:
            assert normalize(key[state][1])==normalize(answer)
        else:key[state]=(state,answer,loc)
    for i,t,state,a,loc in inputs(ROOT/"panels"):
        if "results"in t or "transactions"in t:add(base,i,t,state,a,loc)
    for src,i,u,seed,level,t,state,r,n,total in observations():
        if (i,u)not in buckets:buckets[i,u].update(base[i])
        add(buckets,(i,u),t,state,r["value"],[seed,u,level])
    assert len(buckets)==266 and len(base)==133
    for (i,u),data in sorted(buckets.items()):
        witnesses,cells=recover(names[i],list(data.values()))
        yield dict(id=i,directory=u,states=len(data),projections=cells,tables=list(witnesses),proofs=witnesses)

def cases(certs):
    metadata={i:rec for src in ROLES for i,rec in queries(src)}
    for (i,u),c in certs.items():
        s,q,r,a,m=metadata[i]
        guess=set(a["kept"])|({u}&set(a["named"]))
        assert set(c["tables"])==guess,(i,u,c,guess)
    base={}
    for src,i,u,seed,level,t,state,r,n,total in observations():
        if level=="full":
            base[i,u,seed]=r["value"]
            continue
        s,q,ref,a,m=metadata[i]
        left=base[i,u,seed]
        right=r["value"]
        extra=int(u in certs[i,u]["tables"]and u not in a["kept"])
        assert r["drops"]==bool(extra)
        if extra:assert r["drop"]==left
        if u not in certs[i,u]["tables"]:assert left==right
        same=bool(left and len(left)==len(right))
        separated=disjoint(left,right)
        yield dict(id=i,source=src,sql_group=m["sql_group"],family=s.op,directory=u,seed=seed,level=level,
                   extra=extra,used=int(u in a["kept"]),skipped=int(u not in a["named"]),
                   erased=total-n,total=total,old_n=len(left),new_n=len(right),different=int(left!=right),
                   disjoint=int(separated),both=int(bool(separated and left and right)),
                   same_n=int(same and separated),numeric=int(same and incompatible(left,right)),
                   miss=int(r["miss"]))

def write(name,rows):
    with (OUT/(name+".csv")).open("w")as f:
        w=csv.DictWriter(f,list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

def summary(rows):
    metrics="different disjoint both same_n numeric miss".split()
    groups=defaultdict(list)
    for x in rows:
        if not x["extra"]:continue
        for src in (x["source"],"all"):
            for label in (str(x["seed"]),("new"if x["seed"]in (7817,7819)else "known"),"all"):
                groups[src,label,x["level"]].append(x)
    for (src,label,level),group in sorted(groups.items()):
        byid=defaultdict(list)
        sql=defaultdict(list)
        for r in group:
            byid[r["id"]].append(r)
            sql[r["sql_group"]].append(r)
        out=dict(source=src,seeds=label,level=level,n=len(group),tasks=len(byid),sqls=len(sql))
        for k in metrics:
            out[k]=sum(x[k]for x in group)
            out[k+"_some"]=sum(any(x[k]for x in g)for g in byid.values())
            out[k+"_every"]=sum(all(x[k]for x in g)for g in byid.values())
            out[k+"_macro"]=fmean(fmean(x[k]for x in g)for g in sql.values())
        yield out

def run():
    rec=list(recoveries())
    d={(r["id"],r["directory"]):r for r in rec}
    assert len(d)==266
    changes=Counter()
    for src,dirs in ROLES.items():
        for i,_ in queries(src):
            a,b=(set(d[i,u]["tables"])for u in dirs)
            changes[src,"same"if a==b else "changed"]+=1
    print(changes,sum(len(c["tables"])for c in rec),"necessary inputs")
    (OUT/"certificates.jsonl").write_text("".join(json.dumps(r)+"\n"for r in rec))
    cases_by_id=list(cases(d))
    write("omissions",cases_by_id)
    rows=list(summary(cases_by_id))
    write("omission-rates",rows)
    for r in rows:
        if r["source"]=="all"and r["seeds"]in ("new","all"):
            print(*(r[k]for k in "seeds level n disjoint both same_n numeric miss both_some both_every".split()))
    assert len(cases_by_id)==266*4*5

if __name__=="__main__":run()
