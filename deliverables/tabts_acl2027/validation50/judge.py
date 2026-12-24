"""Controller-only analysis for two sealed TabTS 5.0 forms. No identity inference."""
import argparse
from collections import Counter,defaultdict
from math import ceil,floor
from pathlib import Path
from random import Random
import json
from .sample import digest,files,VERSION

CLARITY=("clear","multiple","missing","unsure")
PLAUSIBLE=("yes","no","unfamiliar")

def require(ok,what):
    if not ok:raise ValueError(what)

def unique(pairs):
    require(len(dict(pairs))==len(pairs),"repeated JSON field")
    return dict(pairs)

def read(raw,body,items):
    data=json.loads(raw.decode("utf-8"),object_pairs_hook=unique)
    require(type(data)is dict and set(data)=={"version","reader","responses"}and
            data["version"]==VERSION and data["reader"]==body["reader"],"wrong reader or version")
    rows=data["responses"]
    require(type(rows)is list and len(rows)==len(items)==60,"expected all 60 responses")
    lookup={p["key"]:item for p,item in zip(body["questions"],items,strict=True)}
    mapped={}
    for r in rows:
        require(type(r)is dict and set(r)=={"key","tables","clarity","plausibility","note"},"wrong fields")
        k=r["key"]
        require(type(k)is str and k in lookup,"unknown or duplicate key")
        item=lookup.pop(k)
        t=r["tables"]
        require(t is None or (type(t)is list and all(type(x)is str and x in item["packet"]["schema"]for x in t)
                              and len(set(t))==len(t)),"check pending, unknown or repeated selections")
        require(r["clarity"]in CLARITY and r["plausibility"]in PLAUSIBLE,"incomplete rating")
        require(type(r["note"])is str and len(r["note"].encode("utf-16-le"))<=1600,"bad note")
        mapped[item["id"]]=r
    require(not lookup and len(mapped)==60,"incomplete set")
    return mapped

def measures(item,a,b):
    gold=set(item["answer"])
    x={}
    for prefix,r in (("a",a),("b",b)):
        t=r["tables"]
        exact=t is not None and set(t)==gold
        x.update({prefix+"_"+k:int(v)for k,v in dict(
            abstain=t is None,exact=exact,cover=t is not None and set(t)>=gold,
            clear=r["clarity"]=="clear",ambiguity=r["clarity"]in ("multiple","missing"),
            plausible=r["plausibility"]=="yes",unfamiliar=r["plausibility"]=="unfamiliar",
            clear_exact=exact and r["clarity"]=="clear").items()})
    both=all(r["tables"]is not None for r in (a,b))
    x.update(both_selected=int(both),agree=int(both and set(a["tables"])==set(b["tables"])),
             both_exact=x["a_exact"]*x["b_exact"],both_clear_exact=x["a_clear_exact"]*x["b_clear_exact"])
    return x

def kappa(counts):
    n=sum(counts.values())
    observed=sum(counts[i,i]for i in CLARITY)/n
    chance=sum(sum(counts[i,k]for k in CLARITY)*sum(counts[k,i]for k in CLARITY)for i in CLARITY)/(n*n)
    return None if chance==1 else (observed-chance)/(1-chance)

def summary(rows,weights):
    size=sum(weights)
    result={k:sum(v[k]*w for (_,a,b,v),w in zip(rows,weights,strict=True))/size for k in rows[0][3]}
    conf=Counter()
    for (_,a,b,_),w in zip(rows,weights,strict=True):conf[a["clarity"],b["clarity"]]+=w
    result["clarity_kappa"]=kappa(conf)
    result["conditional_agreement"]=result["agree"]/result["both_selected"]if result["both_selected"]else None
    return result

def interval(values):
    v=sorted(x for x in values if x is not None)
    if not v:return None
    def q(p):
        z=(len(v)-1)*p
        return v[floor(z)]+(z-floor(z))*(v[ceil(z)]-v[floor(z)])
    return [q(.025),q(.975)]

def report(rows,core):
    freq=Counter((a["clarity"],b["clarity"])for _,a,b,_ in rows)
    out=dict(n=len(rows),readers=2,families=len({i["family"]for i,*_ in rows}),sql=len({i["sql"]for i,*_ in rows}),
             counts={k:sum(x[k]for _,_,_,x in rows)for k in rows[0][3]},
             clarity_A_rows_B_columns={a:{b:freq[a,b]for b in CLARITY}for a in CLARITY},
             raw=[{k:dict(Counter(r[j][k]for r in rows))for k in ("clarity","plausibility")}for j in (1,2)])
    out["primary"]=summary(rows,[1]*len(rows))
    if not core:return out
    groups=defaultdict(list)
    for row in rows:groups[row[0]["source"]].append(row)
    assert len(groups)==6 and all(len(g)==6 for g in groups.values())
    out["source_counts"]={k:len(g)for k,g in groups.items()}
    out["population_weighted"]=summary(rows,[i["population"]for i,*_ in rows])
    rng=Random(8573)
    stats=defaultdict(list)
    g=[v for _,v in sorted(groups.items())]
    for _ in range(10000):
        sample=[rng.choice(group)for group in g for _ in group]
        for k,v in summary(sample,[1]*len(sample)).items():stats[k].append(v)
    out["primary_interval"]={k:dict(percentile95=interval(v),valid=sum(y is not None for y in v))for k,v in stats.items()}
    out["iid_reference_only"]={}
    for k,p in out["primary"].items():
        if p not in (0,1)or k=="clarity_kappa":continue
        n=len(rows)if k!="conditional_agreement"else out["counts"]["both_selected"]
        lo=.025**(1/n)
        out["iid_reference_only"][k]=[lo,1]if p==1 else [0,1-lo]
    return out

def seal(folder,raw):
    folder.mkdir(exist_ok=False)
    for name,data in raw.items():
        p=folder/(name+".json")
        p.write_bytes(data)
        assert p.read_bytes()==data
    (folder/"sealed.sha256").write_text("".join(digest(data)+"  "+name+".json\n"for name,data in raw.items()))

def analyse(raw,folder):
    forms=list(files())
    a,b=[read(raw[body["reader"]],body,items)for body,items in forms]
    seal(folder,raw)
    rows=defaultdict(list)
    flags=[]
    for item in sorted(forms[0][1],key=lambda i:i["id"]):
        i=item["id"]
        x=measures(item,a[i],b[i])
        rows[item["panel"]].append((item,a[i],b[i],x))
        if not x["both_clear_exact"]or any(r["plausibility"]!="yes"or r["note"].strip()for r in (a[i],b[i])):
            opinions=[{k:r[k]for k in ("clarity","plausibility","note")}for r in (a[i],b[i])]
            Random(8563+len(flags)).shuffle(opinions)
            flags.append(dict(case=len(flags)+1,packet=item["packet"],opinions=opinions,status="pending",id=i))
    def save(name,content):
        (folder/name).write_text(json.dumps(content,ensure_ascii=False,allow_nan=False,indent=2)+"\n")
    route=[dict(case=f["case"],id=f.pop("id"))for f in flags]
    save("first-pass.json",flags)
    save("controller-only.json",route)
    save("results.json",dict(version=VERSION,identity="unverified",pending=len(flags),
                             core=report(rows["core"],True),policy=report(rows["policy"],False)))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("A","B","new_folder"):p.add_argument(k,type=Path)
    args=p.parse_args()
    analyse({s:getattr(args,s).read_bytes()for s in "AB"},args.new_folder)
    print("Valid response files. Confirm provenance separately. Results saved in",args.new_folder)
