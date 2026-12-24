"""Freeze two independent presentation orders. A controller alone sees route and label data."""
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
from random import Random
import json,subprocess,sys

ROOT=Path(__file__).resolve().parents[1]
HERE=ROOT/"validation50"
OUT=ROOT/"output/validation-5.0"
WORK=ROOT/"work.nosync/review50/staged"
VERSION="TabTS-5.0-8537"

def digest(data):
    return sha256(data).hexdigest()

def verify():
    for line in (HERE/"inputs.sha256").read_text().splitlines():
        h,path=line.split("  ")
        assert h==digest((ROOT/path).read_bytes())
    assert __debug__ and sys.version_info[:2]==(3,11)

def fetch(where,code):
    return json.loads(subprocess.check_output([sys.executable,"-B","-c",code],cwd=WORK/where))

def source():
    verify()
    core=fetch("5.0/controller",'''import csv,json
from classic.t4.dispatch import tasks,ROOT,read
records={x["id"]:x["kept"]for x in read(ROOT/"audit/reductions.jsonl")}
meta={r["id"]:r for r in csv.DictReader((ROOT/"inventory.csv").read_text().splitlines())}
print(json.dumps({i:[p,records[i],meta[i]["family"],meta[i]["sql_group"]]for i,p in tasks(ROOT,"selection")}))''')
    coverage=fetch("coverage",'''import json
from switch.score import cases
print(json.dumps(cases("5.0"),default=sorted))''')
    messages={x["ticket"]:x["packet"]for x in map(json.loads,(WORK/"coverage/messages.jsonl").read_text().splitlines())}
    groups=defaultdict(list)
    for i,(p,*_)in sorted(core.items()):groups[p["source"]].append(i)
    assert len(core)==400 and len(coverage)==133 and len(messages)==1596 and len(groups)==6
    rng=Random(8537)
    ordinary=[i for s in sorted(groups)for i in rng.sample(groups[s],6)]
    policy=[]
    for s,k,n in [("rel-f1",1,12),("rel-hm",1,6),("rel-hm",0,6)]:
        candidates=[i for i,x in sorted(coverage.items())if x["source"]==s and x["changes"]==k and i not in ordinary]
        policy+=rng.sample(candidates,n)
    names=list(coverage[policy[0]]["input"])*2
    rng.shuffle(names)
    assert len(set(ordinary+policy))==60 and len(names)==24 and set(Counter(names).values())=={2}
    items=[]
    for i,tag in [*((i,None)for i in ordinary),*zip(policy,names,strict=True)]:
        p,g,family,sql=core[i]
        if tag:
            m=coverage[i]
            p,g=messages[m["input"][tag]],m["gold"][tag]
        items.append(dict(id=i,panel="policy"if tag else "core",tag=tag,source=p["source"],family=family,
                          sql=sql,population=len(groups[p["source"]]),answer=sorted(g),packet=p))
    return items

def panels(items,reader):
    indices=list(range(len(items)))
    Random({"A":8551,"B":8563}[reader]).shuffle(indices)
    out=[]
    for j in indices:
        item=items[j]
        packet=item["packet"]
        assert set(packet)<=set("task source prompt schema guide contract common_rules eligibility export_policy".split())
        key=digest((reader+":"+json.dumps(packet,sort_keys=True)).encode())[:24]
        out.append(dict(key=key,packet=packet))
    return dict(version=VERSION,reader=reader,questions=out),indices

def files():
    pool=source()
    checksum=digest(json.dumps(pool,sort_keys=True).encode())
    assert checksum==(HERE/"pool.sha256").read_text().strip()
    for reader in "AB":
        body,order=panels(pool,reader)
        yield body,[pool[i]for i in order]

def generate():
    OUT.mkdir(exist_ok=True)
    html=(HERE/"form.html").read_text()
    assert html.count("/*PACKETS*/")==1
    for body,items in files():
        reader=body["reader"]
        content=json.dumps(body,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
        path=OUT/f"Reader-{reader}.html"
        path.write_text(html.replace("/*PACKETS*/",content))
        assert len(set(x["key"]for x in body["questions"]))==60
        print(reader,len(items),digest(path.read_bytes()))

if __name__=="__main__":
    if "--freeze"in sys.argv:
        data=source()
        with (HERE/"pool.sha256").open("x")as f:f.write(digest(json.dumps(data,sort_keys=True).encode())+"\n")
        for panel in ("core","policy"):
            p=[x for x in data if x["panel"]==panel]
            print(panel,len(p),len(set(r["sql"]for r in p)),len(set(r["family"]for r in p)),Counter(r["source"]for r in p))
    else:generate()
