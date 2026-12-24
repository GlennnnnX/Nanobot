"""Check all concrete lower bounds against the canonical full operational interpretation."""
from collections import defaultdict,Counter
from pathlib import Path
import gzip,json,sys
from classic.grade import grade
from classic.t3.coverage import oracle
from classic.t4.minimum import SUPPLEMENT,digest,disjoint,normalize,recover
from classic.t4.shape import validate
from classic.t4.worlds import construct
from domain import ROOT,OUT,WORK,ROLES,SEEDS,SCHEMA,Reader,read,parse,queries,original,omit,compute

def typed(src,t,rows):
    cols=[i for i,f in enumerate(SCHEMA[src][t].split(", "))if f.endswith(" DOUBLE")]
    if not cols:return sorted(rows)
    def standard(r):
        v=list(r)
        for j in cols:v[j]=float(v[j])or 0.
        return tuple(v)
    return sorted(map(standard,rows))

def accepted(i,r,keys):
    validate(i,r)
    assert grade(dict(keys=keys[i],answer=r),r),i

def sample(file,specs,keys):
    p=json.loads(file.read_text())
    src=p["source"]
    requests=defaultdict(list)
    for j,x in enumerate(p["points"]):
        changes=tuple(tuple(b.split("="))for b in x["changes"].split())
        requests[changes].append((j,x))
    special={(t,v)for k in requests for t,v in k if v!="b1"and v not in SUPPLEMENT}
    pool=construct(src,p["seed"],p["family"],special)
    names=tuple(sorted(pool))
    versions={(t,c):typed(src,t,rows)for t in names for c,rows in pool[t].items()}
    hashes={k:digest(k[0],src,r).hex()for k,r in versions.items()}
    points=[]
    for changes,items in requests.items():
        setting={t:(t,dict(changes).get(t,"b0"))for t in names}
        db={t:versions[k]for t,k in setting.items()}
        state=[hashes[k]for k in setting.values()]
        rd=Reader(db)
        for j,x in items:
            i=x["id"]
            raw=rd.solve(specs[i])if i in specs else oracle(i,db)
            accepted(i,raw,keys)
            points.append(dict(id=i,state=state,j=j,value=raw,agrees=normalize(raw)==normalize(x["answer"])))
    return dict(tables=names,points=points)

def core(keys):
    specs={q["id"]:parse(q)for q in read(ROOT/"requests.jsonl")if q["id"].startswith("q")}
    folder=WORK/"typed"
    folder.mkdir(exist_ok=True)
    names={}
    groups=defaultdict(list)
    issues=[]
    for path in sorted((ROOT/"panels").glob("*.json")):
        dst=folder/(path.name+".gz")
        if not dst.exists():
            payload=sample(path,specs,keys)
            dst.with_suffix(".part").write_bytes(gzip.compress(json.dumps(payload,allow_nan=False).encode(),mtime=0))
            dst.with_suffix(".part").replace(dst)
        data=json.loads(gzip.decompress(dst.read_bytes()))
        for e in data["points"]:
            i=e["id"]
            assert names.setdefault(i,data["tables"])==data["tables"]
            loc=[path.name,e["j"]]
            groups[i].append((tuple(e["state"]),e["value"],loc))
            if not e["agrees"]:issues.append([i,loc])
        print(path.name,len(data["points"]),len(issues))
    return names,groups,issues

def additional(keys):
    sources=defaultdict(list)
    issues=[]
    for src,dirs in ROLES.items():
        items=dict(queries(src))
        for seed in SEEDS:
            db={t:typed(src,t,r)for t,r in original(src,seed).items()}
            hashes={t:digest(t,src,r).hex()for t,r in db.items()}
            names=sorted(db)
            for u in dirs:
                h=json.loads((WORK/"versions"/f"{seed}-{u}.json").read_text())
                assert names==h["tables"]
                for level,rows in omit(db[u],src,seed,u):
                    ds=dict(db,**{u:rows})
                    codes=dict(hashes,**{u:digest(u,src,rows).hex()})
                    state=tuple(codes[t]for t in names)
                    v=h["worlds"][level]
                    assert tuple(v["state"])==state
                    cache={}
                    for i,(s,q,r,a,m) in items.items():
                        val=compute(s,q,ds,u,cache)
                        accepted(i,val,keys)
                        loc=[seed,u,level]
                        if normalize(val)!=normalize(v["answers"][i]["value"]):issues.append([i,loc])
                        sources[i,u].append((state,val,loc))
                print(seed,u,len(issues))
    return sources,issues

def main():
    assert __debug__ and sys.version_info[:2]==(3,11)
    keys={r["id"]:r["keys"]for r in read(ROOT/"reference.jsonl")}
    names,base,issue=core(keys)
    extra,other=additional(keys)
    assert len(base)==400 and len(extra)==266
    pairs=[]
    for i,v in sorted(base.items()):
        w,_=recover(names[i],v)
        pairs.append(dict(id=i,directory="",proofs=w))
    for (i,u),v in sorted(extra.items()):
        w,_=recover(names[i],base[i]+v)
        pairs.append(dict(id=i,directory=u,proofs=w))
    # Consult published annotations only after the answers and witness sets have been generated.
    expected={(r["id"],""):r["tables"]for r in read(ROOT/"audit/minimum.jsonl")}
    expected.update({(r["id"],r["directory"]):r["tables"]for r in read(OUT/"certificates.jsonl")})
    assert all(list(r["proofs"])==expected[r["id"],r["directory"]]for r in pairs)
    unit=Counter()
    single=Counter()
    for (i,u),data in sorted(extra.items()):
        if u in expected[i,""]or u not in expected[i,u]:continue
        grouped=defaultdict(dict)
        for state,val,(seed,_,level)in data:grouped[seed][level]=(state,val)
        for seed,z in grouped.items():
            (x,l),(y,r)=z["full"],z["one"]
            assert [t for t,a,b in zip(names[i],x,y,strict=True)if a!=b]==[u]
            if l and r and disjoint(l,r):single[i]+=1
        unit["added"]+=1
    result=dict(core_checks=sum(map(len,base.values())),extra_checks=sum(map(len,extra.values())),
                extra_unique=sum(len({a for a,b,c in v})for v in extra.values()),
                core_discrepancies=issue,extra_discrepancies=other,
                base=sum(len(r["proofs"])for r in pairs if not r["directory"]),
                paired=sum(len(r["proofs"])for r in pairs if r["directory"]),
                added=unit["added"],one_both=len(single))
    print(result)
    (OUT/"canonical.json").write_text(json.dumps(result,indent=2)+"\n")
    (OUT/"canonical.jsonl").write_text("".join(json.dumps(r)+"\n"for r in pairs))

if __name__=="__main__":main()
