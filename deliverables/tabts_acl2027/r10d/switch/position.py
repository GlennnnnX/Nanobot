"""Keep the answer fixed across paragraph swaps. Use UID equality to reuse earlier calls."""
from argparse import ArgumentParser
from collections import Counter
from datetime import date,timedelta
from hashlib import sha256
from itertools import product
from pathlib import Path
from unittest.mock import patch
import asyncio,json,re
from local4 import archive,limited
from local4.packet import dumps,render
from . import instruction as orig
from .cards import BASE,PROBE,LOOKUPS,policy

HERE=BASE/"switch"
WORK=BASE/"work.nosync/switch/position"
OUT=BASE/"results/switch/position"
NAMES=(("Cedar","Willow"),("Harbor","Valley"))
EARLY=("2025-02-15","2025-05-15","2025-08-15","2025-11-15")
LATER=("2024-02-29","2026-01-01","2025-05-01","2023-07-20")
PROFILE=("Follow the task field. Return only a JSON array of profile names or null, with no explanation or markdown.")
DATE=("Return only the lowercase JSON boolean true or false, without explanation or markdown.")

def cases():
    bags={}
    for v,src,k,j,alias,binding,route,body,heading in product((0,1),LOOKUPS,range(4),range(3),*[(0,1)]*5):
        threshold=(EARLY,LATER)[v][k]
        delta=((-26,0,23),(-1,0,4))[v][j]
        day=str(date.fromisoformat(threshold)+timedelta(days=delta))
        a=NAMES[alias]
        early,late=a[route],a[1-route]
        if v==0:
            intro=f"Export date {day}. The export date governs the entire file, regardless of record dates."
            rule=[f"Exports before {threshold} follow {early}.",f"Exports on or after that date follow {late}."]
            # Restore the referent when the dependent temporal clause is moved first.
            if heading:rule=[f"Exports before that date follow {early}.",f"Exports on or after {threshold} follow {late}."]
            content=[policy(src,i)for i in (0,1)]
        else:
            intro=f"This file was issued on {day}. Use the issue date even for older records. The cutoff is {threshold}."
            rule=[f"The {early} profile applies to files issued earlier than the cutoff.",
                  f"The {late} profile applies starting on the cutoff day."]
            f,t,u=LOOKUPS[src]
            content=[f"The {x} table may lack entries for some IDs in {f}. The {y} table lists every ID of its kind in {f}."
                     for x,y in ((t,u),(u,t))]
        header=" ".join([intro,*rule[::1-2*heading]])
        parts=[a[p]+" policy. "+content[p^binding]for p in (0,1)]
        doc=" ".join([header,*parts[::1-2*body]])
        terms=Counter(re.findall(r"\w+|[^\w\s]",doc))
        assert bags.setdefault((v,src,k,j,alias),terms)==terms
        yield dict(version=v,source=src,cutoff=threshold,day=day,early=int(j==0),phase=("before","on","after")[j],
                   alias=alias,binding=binding,route=route,body=body,heading=heading,
                   target=route^int(day>=threshold),part=content,header=header,doc=doc)

def jobs():
    data={}
    def add(system,payload,*route):
        entries=[dict(role="system",content=system),dict(role="user",content=dumps(payload))]
        u=sha256(render(entries).encode()).hexdigest()
        job=data.setdefault(u,dict(uid=u,messages=entries,positions=[]))
        assert entries==job["messages"]
        job["positions"].append(list(route))
    for i,x in enumerate(cases()):
        add(orig.SYSTEM,dict(task=PROBE,export_policy=x["doc"]),"direct",i)
        a,b=NAMES[x["alias"]]
        question=(f"Which profile applies to this file, {a} or {b}? "
                  "Return a JSON array containing just the applicable profile name, or null to abstain.")
        for key in ("header","doc"):
            add(PROFILE,dict(task=question,export_policy=x[key]),key,i)
        add(DATE,dict(task="Is the file date strictly before the cutoff date?",file_date=x["day"],
                      cutoff_date=x["cutoff"]),"date",i)
        for j,text in enumerate(x["part"]):
            add(orig.SYSTEM,dict(task=PROBE,export_policy=text),"extract",i,j)
    return sorted(data.values(),key=lambda j:render(j["messages"]))

def verify():
    for name in ("position","order"):
        for line in (HERE/(name+".sha256")).read_text().splitlines():
            h,k=line.split("  ")
            assert sha256((BASE/k).read_bytes()).hexdigest()==h

def checked():
    verify()
    data=jobs()
    assert orig.manifest(data)==(HERE/"position.tsv").read_text()
    return data

def reuse():
    old={j["uid"]:r for j,r in orig.sessions()}
    WORK.mkdir(exist_ok=True)
    prev=Counter()
    for j in checked():
        u=j["uid"]
        if u not in old:continue
        prev[j["positions"][0][0]]+=1
        path=WORK/(u+".json")
        payload=dumps(old[u])
        if path.exists():assert path.read_text()==payload
        else:path.write_text(payload)
    assert prev==dict(direct=96,extract=4)
    print("Verified archived prompts",prev,flush=True)

def sessions():
    with patch.multiple(archive,checked=checked,WORK=WORK,OUT=OUT,check=limited.check):
        yield from archive.sessions()

if __name__=="__main__":
    p=ArgumentParser()
    p.add_argument("action",choices=["freeze","test","metal","pack","nanobot"])
    args=p.parse_args()
    if args.action=="freeze":
        entries=jobs()
        print(len(entries),Counter(j["positions"][0][0]for j in entries))
        with (HERE/"position.tsv").open("x")as f:f.write(orig.manifest(entries))
    elif args.action=="test":reuse()
    elif args.action=="metal":
        from local4 import collect
        from selectqa.apple import model
        reuse()
        with patch.multiple(collect,local=model,checked=checked):
            asyncio.run(collect.run(Path("work.nosync/grounding"),False,WORK))
    else:
        with patch.multiple(archive,checked=checked,WORK=WORK,OUT=OUT,check=limited.check):
            if args.action=="pack":archive.pack()
            else:asyncio.run(archive.replay())
