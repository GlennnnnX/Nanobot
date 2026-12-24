"""Build contrastive requests. This stage reads only the released solver inputs."""
from collections import Counter,defaultdict
from dataclasses import astuple, replace
from hashlib import sha256
from itertools import combinations,product
from zipfile import ZipFile
import json,re
from classic.t4.questions import parse
from local4.packet import dumps
from switch.cards import eligibility
from switch.instruction import SYSTEM as DOC
from triage.instruction import TASK, SYSTEM as CORE
from triage.repeat import ROOT,pairs,prompt

HERE=ROOT/"focus"
OUT=ROOT/"results/focus"
WORK=ROOT/"work.nosync/focus"
RACE="rel-f1"
SHOP="rel-hm"
FORUM="rel-stack"
MEASURES={"completed laps":"driver-race completed laps","race points":"driver-race points",
          "position gain":"driver-race qualifying-to-classified position gain"}
GRID=(" Position gain is the qualifying position minus the classified position. For that measurement only, "
      "match qualifying to results on race, driver and constructor and include only matching entries. "
      "Each qualifying entry has one match. A result may lack a qualifying entry.")
TEMPLATES={
    RACE:("Use {x} as the measurement in this report.","The earlier report used {x}."),
    SHOP:("Group this report by {x}.","The earlier report grouped by {x}."),
    FORUM:("Use the per-question {x} count in this report.","The earlier report used the per-question {x} count.")}

def groups():
    with ZipFile(ROOT/"output/Classic400-v5.0-selection-local.zip")as z:
        requests={q["id"]:q for q in map(json.loads,z.read("requests.jsonl").splitlines())
                  if q["source"]in TEMPLATES and q["id"].startswith("q")}
    rows=defaultdict(list)
    for i,q in requests.items():
        s=parse(q)
        rule=eligibility(s.src,q["prompt"]) if s.src!=FORUM else ""
        rows[replace(s,uid="",field=""),rule].append(i)
    for (spec,rule),ids in rows.items():
        for a,b in combinations(sorted(ids),2):
            v,w=requests[a],requests[b]
            x,y=[parse(q).field for q in (v,w)]
            if x==y:continue
            assert "events"not in (x,y)
            key=sha256(str((astuple(spec),sorted((x,y)))).encode()).hexdigest()
            yield key,v,w,spec,rule

def template(a,b,spec):
    src=spec.src
    q=b if parse(a).field=="position gain" else a
    f=parse(q).field
    raw=q["prompt"]
    if src==FORUM:
        text=raw.replace("per-question "+f+" count","per-question count")
    elif src==SHOP:
        assert f in ("colour group","index group","product group")
        text=raw.replace("the source "+f+" text","the original label for the selected attribute")
        text=text.replace("For each "+f+",","For each value of the selected attribute,")
        text=text.replace(f,"the selected attribute")
    elif spec.op=="coverage_gap_detection":
        text=raw.replace("with a completed laps value","eligible for the requested measurement")
    else:
        text=raw.replace(MEASURES[f],"the requested measurement")
    assert text!=raw and all(parse(p).field not in text for p in (a,b) if src!=FORUM)
    if src==FORUM:assert "per-question count"in text
    if src==RACE and "position gain"in {parse(p).field for p in (a,b)}:text+=GRID
    return text

def resolve(src,request):
    current,prior=TEMPLATES[src]
    def match(template):return re.match(re.escape(template).replace(r"\{x\}",r"([a-z ]+)")+r" (.*)",request)
    first=match(current)
    if first:
        field,request=first.groups()
        _,request=match(prior).groups()
    else:
        _,request=match(prior).groups()
        field,request=match(current).groups()
    if src==FORUM:
        return request.replace("per-question count","per-question "+field+" count")
    if src==SHOP:
        return request.replace("the selected attribute",field)
    body=request.removesuffix(GRID)
    if "eligible for the requested measurement"in body:
        return body.replace("eligible for the requested measurement","eligible for "+field)
    return body.replace("the requested measurement",MEASURES[field])

def cells():
    dispatch={}
    for route,sys,p in pairs():
        kind,i,*k=route
        if kind=="core50" and p["source"]==FORUM:dispatch[i,"core"]=(sys,p)
        elif kind=="doc50" and k[0]in ("direct0","direct1"):dispatch[i,k[0]]=(sys,p)
    for key,a,b,spec,rule in groups():
        ids=[a["id"],b["id"]]
        fields=[parse(q).field for q in (a,b)]
        src=spec.src
        slots=("core",) if src==FORUM else ("direct0","direct1")
        body=template(a,b,spec)
        bag=None
        for choice,order,k in product((0,1),(0,1),slots):
            clauses=[s.format(x=fields[j^choice])for j,s in enumerate(TEMPLATES[src])]
            text=" ".join(clauses[::1-2*order])+" "+body
            q=(a,b)[choice]
            active=resolve(src,text)
            assert parse(dict(q,prompt=active))==parse(q),(q["id"],active)
            sys,p=dispatch[ids[choice],k]
            alt_sys,alt=dispatch[ids[1-choice],k]
            assert sys==alt_sys==(CORE if src==FORUM else DOC)
            assert dict(p,prompt=text)==dict(alt,prompt=text)
            assert p.get("eligibility","")==rule
            if src==FORUM:assert p["task"]==TASK
            user=dumps(dict(p,prompt=text))
            tokens=Counter(re.findall(r"\w+|[^\w\s]",user))
            if bag is None:bag=tokens
            assert tokens==bag
            assert all(i not in user for i in ids)
            msg=[dict(role="system",content=sys),dict(role="user",content=user)]
            yield dict(pair="-".join(ids),spec=key,source=src,operation=spec.op,
                       choice=choice,order=order,policy=k,endpoint=ids[choice]),msg

def jobs(model):
    data={}
    for item,msg in cells():
        u=sha256(prompt(model,msg).encode()).hexdigest()
        j=data.setdefault(u,dict(uid=u,messages=msg,positions=[]))
        assert j["messages"]==msg and item not in j["positions"]
        j["positions"].append(item)
    return sorted(data.values(),key=lambda j:prompt(model,j["messages"]))

def manifest(entries):
    return "".join(j["uid"]+"\t"+dumps(j["positions"])+"\n"for j in entries)

if __name__=="__main__":
    assert __debug__
    for model in ("qwen","phi"):
        entries=jobs(model)
        pp=[x for j in entries for x in j["positions"]]
        print(model,len(entries),len(pp),len({x["pair"]for x in pp}),len({x["spec"]for x in pp}),Counter(x["source"]for x in pp))
        assert len(entries)==324 and len(pp)==360
        with (HERE/(model+".tsv")).open("x")as f:f.write(manifest(entries))
