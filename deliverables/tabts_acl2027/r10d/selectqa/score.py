"""Score the sealed execution logs. Never run SQL or import solver code here."""
from collections import Counter,defaultdict
from hashlib import sha256
from math import comb
from statistics import fmean
import csv,gzip,json,sys
import numpy as np
from classic.t4.score import ROOT,read,grade
from classic.t4.minimum import disjoint
from worlds import BASE,WORK,SEED

HERE=BASE/"selectqa"
OUT=BASE/"results/selectqa"
NAMES="all named-3 declared-3 kept-3 named-blind declared-blind kept-blind named-k declared-k kept-k bm25-k bge-k".split()
FIELDS="complete practice zero mean any mixed grammar schema order_flip cover exact tables truncated abstained".split()
GROUPS="family id sql_group answer_group source".split()

def save(path,rows):
    with path.open("w")as f:
        w=csv.DictWriter(f,list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

def gold_edges(rows):
    m=len(rows).bit_length()-1
    edges=[0]*len(rows)
    assert len(rows)==1<<m
    for j in range(m):
        for n,l in enumerate(rows):
            b=1<<j
            if n&b:continue
            r=rows[n|b]
            if l!=r and disjoint(l,r):
                edges[n]|=b
                edges[n|b]|=b
    return edges

def checksets(bits,edges):
    n=len(bits)
    m=n.bit_length()-1
    assert n==1<<m and m>=3 and 0<sum(bits)<n
    assert len(edges)==n and all(x in (0,1) for x in bits)
    assert all(type(e)is int and 0<=e<n for e in edges)
    assert all((edges[v]^edges[v^(1<<j)])&(1<<j)==0 for j in range(m)for v in range(n))
    goal=0
    for e in edges:goal|=e
    result=dict(axes=goal.bit_count(),all_evidence=fmean(x==goal for x in edges))
    for add,name in enumerate(("star","opposite")):
        h=m+1+add
        passes=sum(bits)
        failure_free=comb(passes,h)/comb(n,h)
        result["uniform_fail"+str(h-m)]=1-failure_free
        result["uniform_mixed"+str(h-m)]=1-failure_free-comb(n-passes,h)/comb(n,h)
        counts=[]
        for v in range(n):
            k=bits[v]+sum(bits[v^(1<<j)]for j in range(m))
            if add:k+=bits[n-1-v]
            counts.append(k)
        result[name+"_fail"]=fmean(k<h for k in counts)
        result[name+"_mixed"]=fmean(0<k<h for k in counts)
    return result

def record(r,ref,gold):
    active=r["status"]=="allowed"
    values=r["values"]
    outcomes=r["outcomes"]
    m=len(gold)+1
    assert len(values)==len(outcomes)==(2*m if active else 0)
    if active:
        for j,(v,state)in enumerate(zip(values,outcomes)):
            target=ref["answer"]if j<2 else gold[j//2-1]
            ok=bool(grade(dict(keys=ref["keys"],answer=target),v))
            assert (state=="pass")==ok and (v is not None)==(state in ("pass","wrong"))
    ok=[a=="pass"for a in outcomes]if active else [False]*(2*m)
    both=[x and y for x,y in zip(ok[::2],ok[1::2])]
    sequence=both[1:]
    assert len(sequence)==len(gold)
    bad=Counter(s for s in outcomes if s!="pass")
    info=dict(complete=int(all(sequence)),practice=int(both[0]),zero=int(sequence[0]),
              mean=fmean(sequence),any=int(any(sequence)),mixed=int(min(sequence)!=max(sequence)),
              grammar=int(active),schema=int(any(v is not None for v in values)),
              order_flip=int(any(x!=y for x,y in zip(ok[::2],ok[1::2]))),
              status=r["status"],truncated=int(r["status"]=="truncated"),abstained=int(r["status"]=="abstain"),
              errors=json.dumps(bad,sort_keys=True),bits="".join(str(int(x))for x in sequence))
    return info,sequence

def assemble(block):
    meta={r["id"]:{k:r[k]for k in GROUPS}for r in csv.DictReader((ROOT/"inventory.csv").read_text().splitlines())}
    refs={r["id"]:r for r in read(ROOT/"reference.jsonl")}
    needed={r["id"]:set(r["tables"])for r in read(ROOT/"audit/minimum.jsonl")}
    plan={r["uid"]:r for r in read(HERE/"plan.jsonl")if r["block"]<=block}
    if block:
        bundle=OUT/f"block{block}"
        path=bundle/"responses.jsonl.gz"
        assert sha256(path.read_bytes()).hexdigest()==(bundle/"SHA256SUMS").read_text().split()[0]
        with gzip.open(path,"rt")as h:assert list(plan)==[json.loads(s)["uid"]for s in h]
    labels=("reference",)if not block else NAMES[:(0,4,10,12)[block]]
    data=[]
    mixed=[]
    edges={}
    for src in sorted({r["source"]for r in meta.values()}):
        sample=json.loads((WORK/"expected"/(src+".json")).read_text())
        assert sample["seed"]==SEED
        for j in range(int(block>0),block+1):
            runs=json.loads(gzip.decompress((WORK/f"runs{j}"/(src+".json.gz")).read_bytes()))
            for uid,r in runs.items():
                i=r["id"]
                p=plan.pop(uid)if block else dict(id=i,tables=sample["tables"],arms=[0],block=0)
                assert p["id"]==i and r["uid"]==uid and p["block"]==j and meta[i]["source"]==src
                visible=set(p["tables"])
                assert set(r["mentioned"])<=visible
                gold=sample["answers"][i]
                info,seq=record(r,refs[i],gold)
                info.update(cover=int(needed[i]<=visible),exact=int(needed[i]==visible),tables=len(visible))
                if not block:assert info["complete"]==info["practice"]==1
                for arm in p["arms"]:
                    if arm>=len(labels):continue
                    h=dict(arm=labels[arm],**meta[i],uid=uid)
                    data.append(dict(**h,**info))
                    if info["mixed"]:
                        if i not in edges:edges[i]=gold_edges(gold)
                        mixed.append(dict(**h,**checksets(seq,edges[i])))
    assert not plan and all(Counter(x["id"]for x in data if x["arm"]==a)==Counter(meta.keys())for a in labels)
    return data,mixed

def parts(rows,unit):
    groups=defaultdict(list)
    for x in rows:groups[x[unit]].append(x)
    return np.array([[fmean(r[k]for r in groups[g])for k in FIELDS]for g in sorted(groups)])

def report(rows,folder):
    scores=[]
    differences=[]
    rng=np.random.default_rng(8623)
    draw=rng.integers(30,size=(10000,30))
    arms=sorted({r["arm"]for r in rows})
    index={a:sorted((r for r in rows if r["arm"]==a),key=lambda v:v["id"])for a in arms}
    for name,items in index.items():
        for u in GROUPS:
            v=parts(items,u)
            scores.append(dict(arm=name,unit=u,n=len(items),groups=len(v),**dict(zip(FIELDS,v.mean(0)))))
        if not name.startswith("kept-"):continue
        for other in ("named","declared","all"):
            base=name.replace("kept",other)if other!="all"else other
            if other=="all"and name!="kept-3":continue
            ref=index[base]
            assert [v["id"]for v in ref]==[v["id"]for v in items]
            d=parts(items,"family")-parts(ref,"family")
            p,q=np.quantile(d[draw].mean(axis=1),[.025,.975],axis=0)
            same=sum(x["uid"]==y["uid"]for x,y in zip(items,ref))
            for j,k in enumerate(FIELDS):
                differences.append(dict(arm=name,base=base,field=k,same=same,delta=d[:,j].mean(),lo=p[j],hi=q[j],
                    win=sum(x[k]>y[k]for x,y in zip(items,ref)),lose=sum(x[k]<y[k]for x,y in zip(items,ref))))
    save(folder/"means.csv",scores)
    if differences:save(folder/"pairs.csv",differences)
    for r in scores:
        if r["unit"]=="family":print(r["arm"],*(round(r[f],4)for f in FIELDS[:11]))

if __name__=="__main__":
    assert __debug__
    n=int(sys.argv[1])
    assert n in range(4)
    dest=OUT/f"block{n}"
    dest.mkdir(exist_ok=True,parents=True)
    rows,mixed=assemble(n)
    save(dest/"requests.csv",rows)
    report(rows,dest)
    if mixed:save(dest/"mixed.csv",mixed)
    print("Trials",len(rows),"mixed",Counter(x["arm"]for x in mixed))
