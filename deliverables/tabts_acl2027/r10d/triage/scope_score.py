"""Report matched validity, semantic performance and transitions, without salvaging invalid replies."""
from collections import Counter
from statistics import fmean
import json,sys,csv
from . import scoped,readers
from .repeat import ROOT,pairs,dumps
from switch.score import decode

def reason(raw,p):
    names=p["schema"]
    _,status=decode(raw,names)
    if status!="invalid":return status
    if not raw:return "empty_or_unfinished"
    try:y=json.loads(raw)
    except (ValueError,RecursionError):return "malformed"
    if type(y)is not list or not all(type(x)is str for x in y):return "wrong_type"
    extra=set(y)-set(names)
    if not extra:return "duplicates"
    visible=set(p["contract"]["keys"])|set(p["contract"]["foreign_keys"])
    if extra<=visible:return "other_keys"
    if all(x in dumps(p)for x in extra):return "other_text"
    return "absent"

def run(batch):
    payload={i:p for (t,i,*_),_,p in pairs()if t=="core50"}
    base={i:r for (t,i,*_),r in readers.cases(batch)if t=="core50"}
    new={t[1]:r for j,r in scoped.sessions(batch)for t in j["positions"]}
    assert len(base)==len(payload)==len(new)==400 and base.keys()==payload.keys()==new.keys()
    out=scoped.OUT/batch
    for fmt in ("strict","unfenced"):
        folder=out/fmt
        folder.mkdir(exist_ok=True)
        readers.select(fmt,{(i,):r for i,r in new.items()},folder)
        data={}
        rates=[]
        for arm,src,records,view in (("global",ROOT/"results/readers"/batch/"core50"/fmt,base,lambda p:p),
                                     ("scoped",folder,new,scoped.scope)):
            with (src/"core.csv").open()as f:
                data[arm]={v["id"]:v for v in csv.DictReader(f)}
            reasons=Counter()
            for i,v in data[arm].items():
                r=records[i]
                assert v["uid"]==r["uid"]
                label=reason(readers.raw(r,fmt),view(payload[i]))
                assert (label=="submitted")==bool(int(v["valid"]))
                assert (label=="abstain")==bool(int(v["abstain"]))
                v["status"]=label
                reasons[label]+=1
            assert sum(reasons.values())==400
            info={k:reasons[k]for k in ("submitted","abstain","empty_or_unfinished","malformed","wrong_type",
                  "duplicates","other_keys","other_text","absent")}
            rates.append(dict(arm=arm,**info))
        readers.save(folder/"types.csv",rates)
        joined=[]
        for i,x in data["global"].items():
            y=data["scoped"][i]
            assert int(x["tokens"])>int(y["tokens"])
            fields={}
            for k in ("valid","exact","cover"):
                fields[k]=x[k]+y[k]
            both=fields["valid"]=="11"
            joined.append(dict(id=i,source=x["source"],original=x["status"],new=y["status"],
                               **fields,changed=int(both and x["choice"]!=y["choice"])))
        readers.save(folder/"joined.csv",joined)
        rows=[]
        for k in ("valid","exact","cover"):
            c=Counter(r[k]for r in joined)
            rows.append(dict(target=k,neither=c["00"],gain=c["01"],loss=c["10"],both=c["11"]))
        readers.save(folder/"transitions.csv",rows)
        print(batch,fmt,rates,rows,"changed",sum(r["changed"]for r in joined),
              "tokens",*[round(fmean(float(x["tokens"])for x in g.values()),2)for g in data.values()])

if __name__=="__main__":
    assert __debug__
    run(sys.argv[1])
