"""Independent reconstruction from reference-change indicators and question reader proposals."""
from collections import Counter,defaultdict
from math import prod
from statistics import fmean
from pathlib import Path
import csv,gzip,json
import numpy as np

AUDIT=Path(__file__).resolve().parent/"audit"
PRE=Path(__file__).resolve().parent/"expected/results/exportqa"
RULE="strict-8363-fifth"
def read(name,path=AUDIT/"results/exportqa"):
    with (path/(name+".csv")).open()as f:return list(csv.DictReader(f))
def by(xs,key):
    out=defaultdict(list)
    for x in xs:out[x[key]].append(x)
    return out
def key(r):return r["db"],r["edge"],r["id"]
def subset():
    original=[v for v in read("inventory")if v["source"]in ("bird","spider")]
    assert len(original)==1534 and len({r["db"]for r in original})==31
    assert Counter(r["status"]for r in original)==dict(screen=467,ok=1044,clock=9,budget=1,order=1,sql=12)
    edges={}
    for r in read("edges"):
        name=tuple(r[x]for x in ("db","fact","key","parent","match"))
        edges.setdefault(name,(r["db"],r["edge"]))
    reps=set(edges.values())
    assert len(reps)==88
    def keep(r):return r["source"]in ("spider","bird")and key(r)[:2]in reps
    ev={key(r):r for r in read("evidence")if keep(r)}
    allcases=[r for r in read("protected")if keep(r)]
    assert len(allcases)==4394 and len(ev)==2548
    chosen=defaultdict(dict)
    for r in allcases:
        k=key(r)
        if k in ev:
            assert r["touched"]=="0"and r["identical"]=="1"
            v=ev[k]
            group="control"if v["use"]=="0"else "positive"if v["8293-fifth"]=="1"else "inconclusive"
            assert v["group"]==group
            if group=="inconclusive":continue
        else:
            assert r["touched"]=="1"
            if r[RULE]!="1":continue
            group="directory"
        chosen[k[:2]][k]=group
    assert Counter(z for v in chosen.values()for z in v.values())==dict(control=1639,positive=515,directory=319)
    expected={k:z for v in chosen.values()if len(set(v.values()))==3 for k,z in v.items()}
    active=[r for r in read("triples")if keep(r)and r["mask"]==RULE]
    assert len(active)==len(expected)==1163 and {key(r):r["group"]for r in active}==expected
    assert len({(r["db"],r["id"])for r in active})==529
    print("External selection verified",Counter(expected.values()))
    return active

def metric(rows,respond):
    # Recompute each type from SQL groups, each edge from the three types, then each database.
    def within(s):
        value=[respond(q)for q in s]
        return fmean(x for x,y in value),fmean(y for x,y in value)
    def average(vals):
        x,y=zip(*vals)
        return fmean(x),fmean(y)
    def edge_rate(items):
        parts=[]
        for group in by(items,"group").values():
            parts.append(average([within(p)for p in by(group,"sql").values()]))
        assert len(parts)==3
        return fmean(a for a,b in parts),prod(b for a,b in parts)
    db=[average([edge_rate(e)for e in by(g,"edge").values()])for g in by(rows,"db").values()]
    return np.array(db)

def policy(code,r):
    if code=="--":return (0,0)
    v="1111"if code[1]=="1"else "0110"if code[0]=="1"else "0000"
    return compare(v,r)

def compare(v,r):
    gold={"positive":"0110","control":"0000","directory":"1111"}[r["group"]]
    return sum(a==b for a,b in zip(v,gold,strict=True))/4,int(v==gold)

def check(r,db,label="block",interval=False):
    print(r["source"],r.get("reader",r.get("features","")),r.get("model",""),*np.round(100*db.mean(0),3))
    assert np.allclose(db.mean(0),[float(r["single"]),float(r[label])],atol=1e-10,rtol=0)
    if interval:
        v=np.array([s[1]for s in db])
        ix=np.random.default_rng(8339).integers(0,len(v),(10000,len(v)))
        lo,hi=np.quantile(v[ix].mean(1),[.025,.975])
        assert abs(float(r["block_lo"])-lo)<1e-10 and abs(float(r["block_hi"])-hi)<1e-10

def main():
    items=subset()
    originals={(r["db"],r["id"]):r["uid"]for r in json.loads((AUDIT/"instances.json").read_text())if r["kind"]!="realistic"}
    models={(r["features"],r["model"],r["uid"]):r["chosen"].split()for r in read("handle-proposals")}
    fixed={key(r):r for r in read("roles")if r["source"]!="arc"}
    historical=[k for k in next(iter(fixed.values()))if k.startswith("logged-")]
    assert len(historical)==10
    entries=by(read("direct-jobs"),"kind")
    boolean={r["uid"]:r for r in entries["direct"]}
    assert len(entries["roles"])==529 and sum(r["status"]=="valid"for r in entries["roles"])==519
    assert len(boolean)==4652 and sum(int(r["uses"])for r in boolean.values())==4900
    replies=json.loads(gzip.decompress((AUDIT/"direct-boolean.json.gz").read_bytes()))
    assert set(replies)==set(boolean) and len(set(replies.values()))==5
    for uid,raw in replies.items():
        assert raw.strip()not in ("true","false") and boolean[uid]["status"]=="invalid"
        flag,=json.loads(raw).values()
        assert flag is True
    logs={key(r):r for r in read("direct-choices")}
    assert len(logs)==1225 and all(r["direct"]=="????"for r in logs.values())
    for src,rows in by(items,"source").items():
        assert len(rows)=={"spider":1015,"bird":148}[src]
        for r in read("handle-rates",PRE):
            if not(r["task"]=="triple"and r["source"]==src and r["model"]in ("same","other")):continue
            def response(q):
                selected=models[r["features"],r["model"],originals[q["db"],q["id"]]]
                return policy("".join(str(int(q[k]in selected))for k in ("fact","parent")),q)
            check(r,metric(rows,response),interval=True)
        base={r["reader"]:r for r in read("transfer",PRE)if (r["task"],r["source"],r["scope"],r["edge_unit"],r["policy"])==
            (RULE,src,"entire","mapping","resolve")}
        def score(reader):return metric(rows,lambda q:policy(fixed[key(q)][reader],q))
        qwen={r["reader"]:r for r in read("direct",PRE)if r["source"]==src and
              r["edge_unit"]=="mapping" and r["policy"] in ("resolve","direct") and r["task"]==RULE}
        check(qwen["qwen"],metric(rows,lambda q:compare(logs[key(q)]["direct"],q)),"block_all")
        check(qwen["qwen-roles"],metric(rows,lambda q:policy(logs[key(q)]["roles"],q)),"block_all")
        check(base["phrase"],score("phrase"),"block_all")
        check(base["logged-mean"],np.mean([score(k)for k in historical],axis=0),"block_all")

if __name__=="__main__":main()
