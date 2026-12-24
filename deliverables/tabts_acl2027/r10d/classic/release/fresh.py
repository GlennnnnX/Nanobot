"""Fresh data for old tasks. Keep this entire process and its state private to the evaluator."""
from collections import Counter,defaultdict
from datetime import date,datetime
from hashlib import sha256
from random import Random
from secrets import randbits
from statistics import fmean
import csv,gzip,json

from access import DIRS,interpret
from access_check import compare
from canonical import typed
from domain import compute,omit,ROOT
from run import populations
from rounding import NOTE
from classic.grade import grade
from classic.t3.coverage import oracle
from classic.t4 import dispatch
from classic.t4.minimum import disjoint
from classic.t4.rational import Reader
from classic.t4.shape import validate,schemas
from switch.edition import packets
from switch.reading import resolve
from switch.score import records

def dump(value):
    def calendar(x):
        if isinstance(x,datetime):return x.isoformat(" ")
        if isinstance(x,date):return x.isoformat()
        raise TypeError(type(x))
    return json.dumps(value,separators=(",",":"),allow_nan=False,default=calendar)

def prepare(home,seed):
    if seed is None:seed=randbits(96)
    home.mkdir(mode=0o700)
    base=dict(dispatch.tasks(ROOT,"selection"))
    policies={(i,resolve(p["export_policy"])):p for i,k,p in packets("5.0")if k in ("direct0","direct1")}
    assert (len(base),len(policies))==(400,266)
    meta={r["id"]:r for r in csv.DictReader((ROOT/"inventory.csv").read_text().splitlines())}
    items=[]
    for src in sorted({p["source"]for p in base.values()}):
        bank=populations(src,seed)
        random=Random(f"choice/{seed}/{src}")
        pick={t:random.randrange(2)for t in bank}
        for j in (0,1):
            db={t:typed(src,t,v[pick[t]^j])for t,v in bank.items()}
            for u in ("",*DIRS.get(src,())):
                data=db
                if u:
                    subset=dict(omit(db[u],src,seed,u))["20pct"]
                    data=dict(db,**{u:subset})
                label=f"{src}-{j}-{u or 'full'}"
                encoded=gzip.compress(dump(data).encode(),compresslevel=3,mtime=0)
                (home/(label+".gz")).write_bytes(encoded)
                checksum=sha256(encoded).hexdigest()
                reader=Reader(data)
                cache={}
                for i,p in base.items():
                    if p["source"]!=src:continue
                    q=policies[i,u]if u else p
                    s=interpret(src,q["prompt"])
                    if u:rows=compute(s,None,data,u,cache)
                    else:rows=oracle(i,data)if i.startswith("c")else reader.solve(s)
                    validate(i,rows)
                    compare(s,u,data,rows,(seed,i,j,u))
                    packet=dict(q,task=dispatch.ANSWER,guide=q["guide"]+"\n\n"+NOTE)
                    assert i not in dump(packet)
                    ticket=sha256(dump([seed,i,j,u,checksum,packet]).encode()).hexdigest()
                    items.append(dict(ticket=ticket,id=i,replicate=j,policy=u,db=label,hash=checksum,
                                      family=meta[i]["family"],packet=packet,keys=schemas()[i][1],answer=rows))
        print(src,len(items),flush=True)
    assert len(items)==len({r["ticket"]for r in items})==1332
    items.sort(key=lambda x:x["ticket"])
    (home/"private.json").write_text(dump(dict(seed=seed,items=items)))
    with (home/"blank.jsonl").open("x")as f:
        for r in items:print(dump(dict(ticket=r["ticket"],raw="")),file=f)
    print("Keep all files private. Send only one issued message at a time.")

def issue(home,ticket):
    item,=(r for r in json.loads((home/"private.json").read_bytes())["items"]if r["ticket"]==ticket)
    payload=(home/(item["db"]+".gz")).read_bytes()
    assert sha256(payload).hexdigest()==item["hash"]
    return dict(item["packet"],tables=json.loads(gzip.decompress(payload)))

def report(items,raw):
    if len(items)!=1332 or set(raw)!={r["ticket"]for r in items}:raise ValueError("wrong or incomplete tickets")
    groups=defaultdict(list)
    status=Counter()
    for r in items:
        pred,flag=dispatch.reply(r["id"],r["packet"],raw[r["ticket"]])
        status[flag]+=1
        correct=flag=="submitted" and grade(r,pred["answer"])
        groups[r["id"],r["policy"]].append((r,correct))
    pairs=defaultdict(list)
    for (i,u),two in groups.items():
        (a,x),(b,y)=two
        assert a["replicate"]!=b["replicate"]
        pairs["policy"if u else "core"].append((a["family"],(x+y)/2,int(x and y),disjoint(a["answer"],b["answer"])))
    def scores(rows):
        fam=defaultdict(list)
        for op,_,both,_ in rows:fam[op].append(both)
        forced=[both for _,_,both,d in rows if d]
        return dict(pairs=len(rows),calls=2*len(rows),accuracy=fmean(r[1]for r in rows),
                    both=fmean(r[2]for r in rows),family_both=fmean(fmean(v)for v in fam.values()),
                    disjoint_pairs=len(forced),both_disjoint=fmean(forced)if forced else None)
    return dict(n=len(raw),status=dict(status),**{name:scores(v)for name,v in pairs.items()})

def score(home,path):
    return report(json.loads((home/"private.json").read_bytes())["items"],records(path))
