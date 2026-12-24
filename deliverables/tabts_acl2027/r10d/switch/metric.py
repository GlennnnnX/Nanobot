"""Prespecified model comparisons on the original wording. No generated query is executed."""
from collections import defaultdict
from hashlib import sha256
from zipfile import ZipFile
import csv,json,re
from . import cards,score,instruction
from .reading import save,resolve,readers

BASE=cards.BASE
OUT=score.OUT
INFO=score.cases("4.6")
PACKETS={(i,t):p for i,t,p in cards.packets()}
SOURCES={x["export_policy"]:x["source"]for x in PACKETS.values()}

def fixed():
    for pre in ["frozen","models"]:
        for line in (BASE/("switch/"+pre+".sha256")).read_text().splitlines():
            want,name=line.split("  ")
            assert sha256((BASE/name).read_bytes()).hexdigest()==want
    assert len(SOURCES)==200
    assert all(score.resolve(p["export_policy"])in p["schema"]for p in PACKETS.values())

def encode(v):
    return json.dumps(None if v is None else sorted(v),separators=(",",":"))

def proposals():
    # The caller holds out an operation or domain upstream. Ignore every row supplied k.
    out=defaultdict(dict)
    with (BASE/"results/graded/utility/per-request.csv").open()as f:
        for x in csv.DictReader(f):
            if x["id"]not in INFO or x["budget"]!="blind"or x["method"]=="empty":continue
            name=x["method"]+"-"+x["train"]
            i=x["id"]
            assert i not in out[name]
            out[name][i]=""if int(x["invalid"])else "null"if int(x["abstained"])else encode(x["chosen"].split())
    with ZipFile(BASE/"output/Classic400-v4.6-controller-local.zip")as z:
        rows=list(map(json.loads,z.read("audit/minimum.jsonl").splitlines()))
    out["given"]={r["id"]:encode(r["tables"])for r in rows if r["id"]in INFO}
    assert all(times.keys()==INFO.keys()for times in out.values())
    return out

def compose(p,proposal,rule,probe):
    tables,status=score.decode(proposal,p["schema"])
    if status!="submitted"or rule=="ignore":return proposal
    eligibility=p["eligibility"]
    doc=p["export_policy"]
    valid=set(cards.LOOKUPS[p["source"]][1:])
    if "An absent article entry" in eligibility:valid.remove("articles")
    if rule=="all":add=valid
    elif rule=="first":add={re.search(r"The (\w+) directory may omit",doc)[1]}
    elif rule=="calendar":add={resolve(doc)}
    else:
        assert rule=="probe"
        u,s=probe[doc]
        if u is None:return "null"if s=="abstain"else ""
        add={u}
    return encode(tables | (valid & add))

def qwen():
    free={}
    probes=list(cards.probes())
    docs={}
    records=[]
    for job,r in instruction.sessions():
        for i,tag in job["positions"]:
            t=dict(tokens=r["usage"]["prompt_tokens"],generated=r["usage"]["completion_tokens"],stop=r["stop"])
            if i!="probe":
                item=PACKETS[i,tag]
                assert (i,tag)not in free
                free[i,tag]=r["submitted"]
                _,status=score.decode(r["submitted"],item["schema"])
                records.append(dict(kind="free",id=i,tag=tag,status=status,**t))
            else:
                doc=probes[tag]["export_policy"]
                src=SOURCES[doc]
                allowed=set(cards.LOOKUPS[src][1:])
                val,status=score.decode(r["submitted"],allowed)
                if val is not None and len(val)!=1:val,status=None,"invalid"
                assert doc not in docs
                docs[doc]=(next(iter(val))if val else None,status)
                records.append(dict(kind="probe",id="probe",tag=tag,status=status,**t))
    assert len(records)==1796 and free.keys()==PACKETS.keys()and docs.keys()==SOURCES.keys()
    save("sessions",records)
    diagnostic=[]
    for j,p in enumerate(probes):
        doc=p["export_policy"]
        u,status=docs[doc]
        keys=[(i,k)for (i,k),v in PACKETS.items()if v["export_policy"]==doc]
        a,b=keys[0]
        assert all(b==k for i,k in keys)
        family="dated"if b.startswith("dated")else b[:-1]
        day=INFO[a]["date"]if family=="dated"else ""
        diagnostic.append(dict(probe=j,source=SOURCES[doc],tag=b,kind=family,day=day,
                            uses=len(keys),correct=int(u==resolve(doc)),status=status,want=resolve(doc),actual=u or ""))
    save("probes",diagnostic)
    numbers=[]
    for k in ("all","kind","source","day","tag"):
        for label in sorted({x.get(k,"all")for x in diagnostic}):
            v=[r for r in diagnostic if r.get(k,"all")==label]
            numbers.append(dict(field=k,level=label,n=len(v),uses=sum(x["uses"]for x in v),
                  right=sum(x["correct"]for x in v),weighted=sum(x["correct"]*x["uses"]for x in v),
                  wrong=sum(x["status"]=="submitted"and not x["correct"]for x in v),
                  invalid=sum(x["status"]=="invalid"for x in v),abstain=sum(x["status"]=="abstain"for x in v)))
    assert numbers[0]["uses"]==1596
    save("probe-summary",numbers)
    return free,docs

def technologies(actual):
    docs={}
    if actual:
        free,docs=qwen()
        yield "qwen3","free",free
    rules=["ignore","all","first","calendar"]+(["probe"]if actual else [])
    methods=proposals()
    assert ("qwen3-none"in methods)==actual
    for label,guess in methods.items():
        for rule in rules:
            yield label,rule,{(i,k):compose(p,guess[i],rule,docs)for (i,k),p in PACKETS.items()}
    for who,answers in readers().items():
        yield "batch-"+who,"blind",{k:encode(v)for k,v in answers.items()}

def study(actual):
    fixed()
    summary=[]
    items=[]
    free=[]
    for name,rule,answers in technologies(actual):
        wire={INFO[i]["input"][k]:r for (i,k),r in answers.items()}
        records=score.score(INFO,wire)
        if name=="given"and rule=="calendar":assert sum(r["all"]for r in records)==133
        for v in score.report(records):
            summary.append(dict(method=name,policy=rule,**v))
            if v["group"]=="all"and v["unit"]=="id"and name in ("batch-A","batch-B","qwen3","given","lex-kept","qwen3-none","prior-kept"):
                print(name,rule,*(round(float(v[k])*133,2)for k in ("direct","opposed","cube","all","exact")))
        for v in records:items.append(dict(method=name,policy=rule,**v))
        if rule=="free":
            for (i,k),raw in answers.items():
                m=INFO[i]
                pred,status=score.decode(raw,m["schema"])
                gold=m["gold"][k]
                free.append(dict(id=i,tag=k,source=m["source"],date=m["date"],changes=m["changes"],status=status,
                              correct=int(pred==gold),want=" ".join(sorted(gold)),predicted=" ".join(sorted(pred or []))))
    if actual:
        save("comparisons",summary)
        save("items",items)
        save("free",free)
    return summary

if __name__=="__main__":
    import sys
    if sys.argv[1:]not in ([],["--dry"]):raise SystemExit("pass --dry before Qwen collection")
    study("--dry"not in sys.argv)
