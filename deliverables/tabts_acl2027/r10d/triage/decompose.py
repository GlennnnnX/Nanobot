"""Apply the frozen combinator to the v5.0 experiments and check the block identity."""
from collections import defaultdict
from itertools import combinations
from zipfile import ZipFile
import csv,json,sys
from statistics import fmean
from switch import score,metric,cards
from . import readers,repeat

OUT=repeat.OUT
def load(path):
    with path.open()as f:return list(csv.DictReader(f))

def choice(r):
    return dict(invalid="",abstain="null").get(r["choice"],r["choice"])

def identity(info,gold):
    count=0
    for i,m in info.items():
        left,right=(m["gold"][k]for k in score.DIRECT)
        assert left&right==gold[i]
        for n in range(len(m["schema"])+1):
            for subset in combinations(sorted(m["schema"]),n):
                ok=[]
                for tag in score.DIRECT:
                    raw=metric.compose(metric.PACKETS[i,tag],json.dumps(subset),"calendar",{})
                    ok.append(set(json.loads(raw))==m["gold"][tag])
                assert all(ok)==(set(subset)==gold[i])
                count+=1
    return count

def policy(batch,fmt):
    path=OUT/("original"if batch=="qwen50"else batch)/"probe"/fmt
    p=load(path/"probes.csv")
    probes=list(cards.probes())
    assert len(p)==len(probes)==200
    out={}
    for j,r in enumerate(p):
        text=probes[j]["export_policy"]
        assert text not in out and j==int(r["doc"])
        out[text]=(r["choice"]or None,r["status"])
    return out

def weighting(rows,tag,data):
    values=defaultdict(lambda:defaultdict(list))
    for (i,k),pred in rows.items():
        target=metric.INFO[i]["gold"][k]
        obs=(int(pred==target),int(pred is not None and pred>=target),int(pred is not None))
        for unit,key in [("request",i),("document",data[i,k]["export_policy"]),("sql",metric.INFO[i]["sql_group"])]:
            values[unit][key].append(obs)
    assert len(rows)==1596 and list(map(len,values.values()))==[133,200,127]
    for unit,bins in values.items():
        yield dict(model=tag,unit=unit,groups=len(bins),**{name:fmean(fmean(x[j]for x in v)for v in bins.values())
                for j,name in enumerate(("exact","cover","valid"))})

def run(batch,fmt):
    info=metric.INFO
    out=OUT/batch/"doc50"/fmt
    with ZipFile(repeat.ROOT/"output/Classic400-v5.0-controller-local.zip")as z:
        gold={r["id"]:set(r["kept"])for r in map(json.loads,z.read("audit/reductions.jsonl").splitlines())if r["id"]in info}
    assert len(gold)==133
    checked=identity(info,gold)
    print(batch,fmt,checked,"sets checked")
    data={(i,k):p for (t,i,*z),_,p in repeat.pairs()if t=="doc50"for k, in (z,)}
    assert data.keys()==metric.PACKETS.keys()
    for key,p in data.items():
        assert all(p[k]==metric.PACKETS[key][k]for k in ("source","eligibility","export_policy","schema"))
    choices=defaultdict(dict)
    choices["given"]={i:metric.encode(gold[i])for i in info}
    for r in load(repeat.ROOT/"results/reading50/predictions.csv"):
        if r["id"]in info and r["budget"]=="blind"and r["train"]=="kept"and r["method"]in ("lex","bge","e5","prior"):
            choices[r["method"]][r["id"]]=metric.encode(r["chosen"].split())
    choices["reader"]={r["id"]:choice(r)for r in load(OUT/batch/"core50"/fmt/"core.csv")if r["id"]in info}
    assert len(choices)==6
    probe=policy(batch,fmt)
    summary=[]
    weighted=[]
    for method,base in choices.items():
        assert base.keys()==info.keys()
        for rule in ("ignore","first","probe","calendar"):
            raw={info[i]["input"][k]:metric.compose(p,base[i],rule,probe)for (i,k),p in data.items()}
            rows=score.score(info,raw)
            if method in ("given","lex","reader"):
                sets={(i,k):score.decode(raw[m["input"][k]],m["schema"])[0]for i,m in info.items()for k in m["input"]}
                weighted.extend(weighting(sets,method+"-"+rule,data))
            if rule=="calendar":
                for v in rows:
                    i=v["id"]
                    hit=score.decode(base[i],info[i]["schema"])[0]==gold[i]
                    assert hit==v["direct"]==v["cube"]==v["all"]
            summary.extend(dict(base=method,rule=rule,**v)for v in score.report(rows))
            if method in ("lex","given","reader"):
                print(method,rule,round(sum(v["exact"]for v in rows)*12),*(sum(v[k]for v in rows)
                      for k in ("direct","reverse","opposed","cube","all")))
    readers.save(out/"combination.csv",summary)
    blocks=defaultdict(dict)
    for r in load(out/"packets.csv"):
        i=r["id"]
        blocks[i][r["tag"]]=score.decode(choice(r),info[i]["schema"])[0]
    weighted.extend(weighting({(i,k):v for i,p in blocks.items()for k,v in p.items()},"whole",data))
    readers.save(out/"weights.csv",weighted)
    diagnostics=[]
    for i,m in sorted(info.items()):
        p=blocks[i]
        first,second=(p[k]for k in score.DIRECT)
        valid=first is not None and second is not None
        full=m["schema"]
        diagnostics.append(dict(id=i,changes=m["changes"],source=m["source"],direct_valid=int(valid),
             direct_same=int(valid and first==second),direct_full=int(first==second==full),
             direct_both=int(all(p[k]==m["gold"][k]for k in score.DIRECT)),
             constant=int(None not in p.values()and len(set(p.values()))==1),
             only_full=int(all(s==full for s in p.values())),full=sum(s==full for s in p.values()),
             exact=sum(v==m["gold"][k]for k,v in p.items()),cover=sum(v is not None and v>=m["gold"][k]for k,v in p.items())))
    readers.save(out/"behavior.csv",diagnostics)
    for label in (0,1):
        sub=[r for r in diagnostics if r["changes"]==label]
        print(label,len(sub),{k:sum(r[k]for r in sub)for k in list(sub[0])[3:]})

if __name__=="__main__":
    assert __debug__
    for fmt in ("strict","unfenced"):run(sys.argv[1],fmt)
