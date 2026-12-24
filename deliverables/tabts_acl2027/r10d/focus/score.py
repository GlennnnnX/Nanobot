"""Score field and policy flips. Programs never receive a pair ID, status or true field."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from statistics import fmean
from zipfile import ZipFile
import csv,json
import numpy as np
from triage.readers import raw,save
from triage.predict import fit
from triage.design import lexical
from switch.score import decode,resolve
from .build import ROOT,OUT,cells,FORUM,resolve as current
from .run import sessions

def key(x):
    return x["pair"],x["choice"],x["order"],x["policy"]

def records():
    with ZipFile(ROOT/"output/Classic400-v5.0-controller-local.zip")as z:
        info={r["id"]:r for r in csv.DictReader(z.read("inventory.csv").decode().splitlines())}
        tasks={q["id"]:q for q in map(json.loads,z.read("requests.jsonl").splitlines())}
        targets={r["id"]:set(r["tables"])for r in map(json.loads,z.read("audit/minimum.jsonl").splitlines())}
        outputs=json.loads(z.read("row-schema.json"))
    labels={(r["id"],r["directory"]):set(r["tables"])for r in map(json.loads,
        (ROOT/"results/switch/certificates.jsonl").read_text().splitlines())}
    data={}
    for x,msg in cells():
        p=json.loads(msg[1]["content"])
        i=x["endpoint"]
        src=x["source"]
        a,b=x["pair"].split("-")
        assert outputs[a]==outputs[b] and info[i]["family"]==x["operation"] and src==info[i]["source"]
        y=targets[i] if src==FORUM else labels[i,resolve(p["export_policy"])]
        assert key(x)not in data
        data[key(x)]=(x,p,y)
    assert len(data)==360
    return data,info,tasks,targets

def predicted(data,info,tasks,targets,mode):
    def add(p):
        if "export_policy"not in p:return set()
        assert "An absent article entry" not in p["eligibility"]
        return {resolve(p["export_policy"])}
    groups=defaultdict(list)
    for k,(x,p,_)in data.items():groups[x["source"],x["operation"]].append(k)
    results={}
    for (src,op),keys in sorted(groups.items()):
        ids=[i for i,r in info.items() if r["source"]==src and r["family"]!=op]
        freq=Counter(info[i]["sql_group"]for i in ids)
        weights=np.array([1/freq[info[i]["sql_group"]] for i in ids]+[0.]*len(keys))
        ps=[data[k][1] for k in keys]
        tables=list(ps[0]["schema"])
        prompts=[tasks[i]["prompt"]for i in ids]+[
            current(src,p["prompt"]) if mode=="resolved" else p["prompt"] for p in ps]
        labels=np.zeros((len(prompts),len(tables)))
        labels[:len(ids)]=[[int(t in targets[i])for t in tables]for i in ids]
        train=weights>0
        scores=fit(train,labels,weights,lexical(prompts,train,weights))
        for k,p,row in zip(keys,ps,scores,strict=True):
            chosen={t for t,v in zip(tables,row,strict=True)if v>=.5}|add(p)
            results[k]=json.dumps(sorted(chosen))
    return results

def grade(data,answers,method):
    assert data.keys()==answers.keys()
    item=[]
    groups=defaultdict(dict)
    for k,(x,p,y)in data.items():
        choice,status=decode(answers[k],p["schema"])
        item.append(dict(method=method,**x,status=status,valid=int(status=="submitted"),exact=int(choice==y),
            covered=int(choice is not None and choice>=y),gold=" ".join(sorted(y)),
            chosen=" ".join(sorted(choice or []))))
        groups[x["pair"]][k[1:]]=choice,y,item[-1]
    blocks=[]
    for label,group in groups.items():
        m=next(iter(group.values()))[2]
        out={k:m[k]for k in ("method","pair","spec","source","operation")}
        nt=len({frozenset(t)for p,t,r in group.values()})
        size=len(group)
        assert (size,nt)in {(8,2),(8,4),(4,2)}
        def stat(k):return fmean(r[k]for _,_,r in group.values())
        out.update(n=size,targets=nt,perfect=int(all(r["exact"]for _,_,r in group.values())),
                   exact=stat("exact"),covered=stat("covered"),valid=stat("valid"))
        for j,axis in enumerate(("field","order","policy")):
            if size==4 and j==2:
                for f in ("different","valid","changed","both","hit"):out[axis+"_"+f]=""
                continue
            metrics=defaultdict(list)
            for k,(a,f,r)in group.items():
                if k[j]not in (0,"direct0"):continue
                other=list(k)
                other[j]=1 if j!=2 else "direct1"
                b,g,s=group[tuple(other)]
                ok=a is not None and b is not None
                if j==1:assert f==g
                metrics["different"].append(f!=g)
                metrics["valid"].append(ok)
                metrics["changed"].append(ok and a!=b)
                metrics["both"].append(r["exact"] and s["exact"])
                metrics["hit"].append(ok and a-b==f-g and b-a==g-f)
            for metric,v in metrics.items():
                assert len(v)*2==size
                out[axis+"_"+metric]=fmean(v)
        assert out["order_different"]==0 and out["field_different"]in (0,1)
        out["arm"]=("forum" if size==4 else "crossed" if nt==4 else
                    "policy_only" if out["field_different"]==0 else "field_only")
        blocks.append(out)
    assert Counter(x["arm"]for x in blocks)==dict(crossed=27,forum=26,field_only=1,policy_only=4)
    return item,blocks

def summarize(rows):
    for arm in ("crossed","forum","policy_only","field_only"):
        selected=[x for x in rows if x["arm"]==arm]
        for unit in ("pair","spec"):
            by=defaultdict(list)
            for x in selected:by[x[unit]].append(x)
            fields=("perfect","exact","covered","valid","field_changed","field_both","field_valid",
                    "order_changed","order_both","order_valid","policy_changed","policy_both","policy_valid")
            def avg(k):
                return fmean(fmean(r[k]for r in g)for g in by.values()) if selected[0][k]!="" else ""
            yield dict(method=selected[0]["method"],arm=arm,unit=unit,n=len(by),pairs=len(selected),
                       **{k:avg(k)for k in fields})

def comparisons(data,info,tasks,targets,model):
    if model=="control":
        for method in ("lex","resolved"):
            yield method,predicted(data,info,tasks,targets,method)
        unions=defaultdict(set)
        for x,p,y in data.values():unions[x["pair"]]|=y
        yield "union",{k:json.dumps(sorted(unions[k[0]]))for k in data}
        yield "gold",{k:json.dumps(sorted(v[2]))for k,v in data.items()}
    else:
        data=list(sessions(model))
        assert len(data)==324
        for fmt in ("strict","unfenced"):
            yield model+"-"+fmt,{key(x):raw(r,fmt)for j,r in data for x in j["positions"]}

def main(model):
    data,info,tasks,targets=records()
    dest=OUT/model
    dest.mkdir(parents=True,exist_ok=True)
    items=[]
    groups=[]
    rates=[]
    for method,pred in comparisons(data,info,tasks,targets,model):
        i,g=grade(data,pred,method)
        if method=="gold":assert all(r["perfect"]for r in g)
        if method=="union":assert all(r["covered"]and not r["perfect"]for r in g)
        items.extend(i)
        groups.extend(g)
        rates.extend(summarize(g))
    for k,rows in (("cells",items),("groups",groups),("rates",rates)):save(dest/(k+".csv"),rows)
    for r in rates:
        if r["unit"]=="pair"and r["arm"]in ("crossed","forum"):
            print(r["method"],r["arm"],r["n"],*(round(r[k],4)for k in ("perfect","exact","covered","valid","field_changed","order_changed")))

if __name__=="__main__":
    assert __debug__
    parser=ArgumentParser()
    parser.add_argument("model",choices=("control","qwen","phi"))
    main(parser.parse_args().model)
