"""Score exact arrays, then do a separate outer-fence sensitivity check. Never repair a reply."""
from argparse import ArgumentParser
from collections import defaultdict
from statistics import fmean
from unittest.mock import patch
from zipfile import ZipFile
import csv, json, re
from switch import cards, instruction as doc, position, position_score as pos, score
from . import instruction as core
from .local_read import sessions
from .repeat import OUT, ROOT, BATCHES

def save(path,rows):
    with path.open("w")as f:
        w=csv.DictWriter(f,rows[0].keys(),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

def raw(r,fmt):
    if r["finish"]!="stop":return ""
    text=r["submitted"].strip()
    if fmt=="unfenced":
        match=re.fullmatch(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```",text,re.S|re.I)
        if match:return match[1].strip()
    return text

def cases(batch):
    if batch=="original":
        for j,r in core.sessions():
            for i in j["positions"]:yield ("core46",i),r
        for j,r in doc.sessions():
            for i,k in j["positions"]:
                yield (("probe",k)if i=="probe"else ("doc46",i,k)),r
        for j,r in position.sessions():
            for t in j["positions"]:yield ("position",*t),r
    else:
        for j,r in sessions(batch):
            for t in j["positions"]:yield tuple(t),r

def aggregate(rows,metrics):
    for unit in ("id","family","source","sql_group","answer_group"):
        group=defaultdict(list)
        for r in rows:group[r[unit]].append(r)
        def avg(k):return fmean(fmean(x[k]for x in p)for p in group.values())
        yield dict(unit=unit,n=len(group),**{k:avg(k)for k in metrics})

def prop(fmt,r,allowed):
    pred,status=score.decode(raw(r,fmt),allowed)
    return pred,dict(valid=int(status=="submitted"),invalid=int(status=="invalid"),
                     abstain=int(status=="abstain"),cost=len(pred or []),
                     tokens=r["usage"]["prompt_tokens"],tokens_out=r["usage"]["completion_tokens"],
                     uid=r["uid"],length=int(r["finish"]=="length"),choice=json.dumps(sorted(pred)) if pred is not None else status)

def select(fmt,rows,folder):
    with ZipFile(ROOT/"output/Classic400-v4.6-controller-local.zip")as z:
        meta={r["id"]:{k:r[k]for k in score.ACROSS}for r in csv.DictReader(z.read("inventory.csv").decode().splitlines())}
        gold={r["id"]:set(r["tables"])for r in map(json.loads,z.read("audit/minimum.jsonl").splitlines())}
        schema=json.loads(z.read("schema.json"))
    assert len(rows)==400
    data=[]
    for i,m in sorted(meta.items()):
        pred,fields=prop(fmt,rows[i,],schema[m["source"]])
        data.append(dict(**m,exact=int(pred==gold[i]),cover=int(pred is not None and pred>=gold[i]),**fields))
    save(folder/"core.csv",data)
    result=list(aggregate(data,("exact","cover","cost","valid","invalid","abstain","length","tokens","tokens_out")))
    save(folder/"means.csv",result)
    print(folder.parent.parent.name,folder.parent.name,fmt,*(sum(r[k]for r in data)for k in ("exact","cover","invalid","abstain")))

def docs(fmt,rows,folder):
    info=score.cases("4.6")
    assert len(rows)==1596
    packets=[]
    raw_by_tag={}
    for i,m in sorted(info.items()):
        for k,ticket in m["input"].items():
            r=rows[i,k]
            y=m["gold"][k]
            pred,fields=prop(fmt,r,m["schema"])
            packets.append(dict(id=i,tag=k,exact=int(pred==y),cover=int(pred is not None and pred>=y),**fields))
            raw_by_tag[ticket]=raw(r,fmt)
    data=score.score(info,raw_by_tag)
    save(folder/"docs.csv",data)
    save(folder/"packets.csv",packets)
    save(folder/"rates.csv",list(score.report(data)))
    print(folder.parent.parent.name,folder.parent.name,fmt,*(sum(x[k]for x in packets)for k in ("exact","cover","invalid","abstain")),
          *(sum(r[k]for r in data)for k in ("direct","opposed","cube","all")))

def routing(fmt,rows,folder):
    assert len(rows)==200
    sources={x["export_policy"]:x["source"] for _,_,x in cards.packets()}
    result=[]
    for k,p in enumerate(cards.probes()):
        d=p["export_policy"]
        allowed=cards.LOOKUPS[sources[d]][1:]
        val,status=score.decode(raw(rows[k,],fmt),allowed)
        if val is not None and len(val)!=1:val,status=None,"invalid"
        result.append(dict(doc=k,dated=int(d.startswith("Export date")),valid=int(status=="submitted"),
                           right=int(val=={score.resolve(d)}),status=status,choice=next(iter(val))if val else ""))
    save(folder/"probes.csv",result)

def layout(fmt,rows,folder):
    def responses():
        by={}
        for key,r in rows.items():
            j,answer=by.setdefault(r["uid"],(dict(uid=r["uid"],positions=[]),dict(r,submitted=raw(r,fmt))))
            j["positions"].append(key)
        yield from by.values()
    with patch.multiple(pos,sessions=responses,save=lambda name,v:save(folder/(name+".csv"),v)):
        data=list(pos.join())
    save(folder/"cells.csv",data)
    rates=list(pos.rates(data))
    for r in rates:
        sub=[x for x in data if x["version"]==r["version"] and x.get(r["group"],"all")==r["value"]]
        keys=("source","cutoff","day","alias","binding","route","body","heading")
        allcells={tuple(x[k]for k in keys):x for x in data if x["version"]==r["version"]}
        for axis in ("body","heading","binding","route"):
            def valid(x):return x[r["method"]]>=0
            r[axis+"_valid"]=sum(valid(x) and valid(allcells[tuple(1-x[k]if k==axis else x[k]for k in keys)])for x in sub)
            if r["group"]=="all":assert r[axis+"_valid"]%2==r[axis+"_changed"]%2==0
    save(folder/"rates.csv",rates)
    for r in rates:
        if r["group"]=="all"and r["method"] in ("direct","doc"):
            print(folder.parent.parent.name,fmt,*(r[k] for k in ("version","method","valid","correct","first","pass4")),
                  *(r[k]//2 for k in ("body_changed","body_valid","route_changed","route_valid")))

def run(batch):
    grouped=defaultdict(dict)
    for (kind,*path),r in cases(batch):
        assert tuple(path)not in grouped[kind]
        grouped[kind][tuple(path)]=r
    for kind,values in grouped.items():
        for fmt in ("strict","unfenced"):
            folder=OUT/batch/kind/fmt
            folder.mkdir(parents=True,exist_ok=True)
            fn={"core":select,"doc":docs,"probe":routing,"position":layout}[kind.rstrip("0456")]
            fn(fmt,values,folder)

if __name__=="__main__":
    assert __debug__
    p=ArgumentParser()
    p.add_argument("batch",choices=("original",*BATCHES))
    run(p.parse_args().batch)
