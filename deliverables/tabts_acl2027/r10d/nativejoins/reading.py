"""Score the sealed adversarial annotations, never exporting questions or SQL."""
from collections import Counter,defaultdict
from hashlib import sha256
from itertools import combinations
from random import Random
import json

from .check import ROOT,OUT,save
from .followup import load
from .packet import SESSIONS,HERE,inputs,ordered,encode

def verify_inputs():
    content=inputs()
    records=[dict(x)for x,p in content]
    for lab,seed in SESSIONS.items():
        f=f"review/native65/{lab}/questions.jsonl"
        digests={v:k for k,v in (line.split("  ",1)for line in (HERE/"frozen.sha256").read_text().splitlines())}
        data=ordered(content,lab)
        assert sha256(encode(data)).hexdigest()==digests[f]
        seq=records.copy()
        Random(seed).shuffle(seq)
        for r,(case,(meta,p)) in zip(seq,data.items(),strict=True):
            assert r["sql"]==meta["sql"] and r["db"]==meta["db"]
            r[lab]=case
    save(OUT/"locations.csv",records)

def review(lab,known):
    rows=[json.loads(t)for t in (HERE/lab/"responses.jsonl").read_text().splitlines()if t.strip()]
    ids=Counter(r.get("case")for r in rows)
    assert set(ids)<=known
    return {r["case"]:r for r in rows if ids[r["case"]]==1}

def majority(votes):
    x,n=Counter(votes).most_common(1)[0]
    return x if n>=2 else None

def score():
    for line in (HERE/"submissions.sha256").read_text().splitlines():
        h,k=line.split("  ")
        assert sha256((ROOT/k).read_bytes()).hexdigest()==h
    meta=load("locations")
    records=load("final")
    directory=defaultdict(dict)
    for r in records:
        if int(r["ordered"]):continue
        directory[r["db"],r["sql"]][r["uncovered"]]=r
    screen={(r["db"],r["sql"]):r for r in load("star-screen")if r["status"]=="ok"}
    skeletons=defaultdict(Counter)
    for r in meta:
        k=r["db"],r["sql"]
        skeletons[r["skeleton"]][next(iter(directory[k].values()))["complete"]]+=1
    assert len(meta)==len(directory)==len({r["id"]for r in meta})==202
    raw={lab:review(lab,{x[lab]for x in meta})for lab in SESSIONS}
    programs=[]
    links=[]
    for r in meta:
        k=r["db"],r["sql"]
        rows=directory[k]
        all_tables=frozenset(rows)|{screen[k]["fact"]}
        a,={frozenset(q["complete"].split())for q in rows.values()}
        drop=all_tables-a
        choices={}
        row=dict(r,conflict=int(len(skeletons[r["skeleton"]])>1),targets=len(all_tables),
                 constant=int(not a),omit=" ".join(sorted(drop)),keep_all=int(not drop))
        for lab,answers in raw.items():
            resp=answers.get(r[lab],{})
            got=resp.get("drop")
            valid=type(got)is list and all(type(t)is str and t in all_tables for t in got)and len(set(got))==len(got)
            choices[lab]=frozenset(got)if valid else None
            issue=resp.get("issue","missing")
            row[lab+"_issue"]=issue
            row[lab+"_drop"]=" ".join(sorted(got))if valid else "?"
            row[lab+"_ok"]=int(choices[lab]==drop)
        votes=list(choices.values())
        row.update(consensus=int(majority(votes)==drop),
                    agree=int(votes[0]is not None and len(set(votes))==1),
                    all_correct=int(all(v==drop for v in votes)),
                    none_correct=int(all(v!=drop for v in votes)),
                    choice=int(any(row[x+"_issue"]in ("choice","unsure")for x in SESSIONS)))
        for x,y in combinations(choices,2):
            row[x+"_"+y]=int(choices[x] is not None and choices[x]==choices[y])
        programs.append(row)
        for u,f in sorted(rows.items()):
            needed=int(u in a)
            v=dict(id=r["id"],db=r["db"],sql=r["sql"],target=u,needed=needed,constant=row["constant"],
                   change=f["change"],conflict=row["conflict"])
            votes=[]
            for x,guess in choices.items():
                need=int(u not in guess)if guess is not None else -1
                votes.append(need)
                v[x]=need
                v[x+"_ok"]=int(need==needed)
            v.update(consensus=int(majority(votes)==needed),all_correct=int(all(q==needed for q in votes)))
            links.append(v)
    assert len(links)==229
    for name,data in (("review",programs),("decisions",links)):
        save(OUT/(name+".csv"),data)
    print("Skeletons, conflicting, ceiling",len(skeletons),sum(len(c)>1 for c in skeletons.values()),
          sum(max(c.values())for c in skeletons.values()))
    summary=[]
    def summarize(kind,label,data):
        cols=[v+"_ok" for v in SESSIONS]+["consensus","all_correct"]
        if kind=="set":
            cols+=["keep_all","agree","none_correct","choice"]+[x+"_"+y for x,y in combinations(SESSIONS,2)]
        summary.append(dict(unit=kind,subset=label,n=len(data),db=len({x["db"] for x in data}),
                      **{c:sum(x[c]for x in data)for c in cols}))
    for name,rows in (("set",programs),("link",links)):
        summarize(name,"all",rows)
        for flag in (0,1):
            subset=[r for r in rows if r["conflict"]==flag]
            summarize(name,"conflict"if flag else"unanimous_skeleton",subset)
            field="keep_all"if name=="set"else"needed"
            summarize(name,field+"_"+str(flag),[r for r in rows if r[field]==flag])
        for db in sorted({r["db"]for r in rows}):
            summarize(name,"db-"+db,[r for r in rows if r["db"]==db])
    for r in summary:
        if not r["subset"].startswith("db-"):print(*r.values())
    save(OUT/"review-means.csv",summary)

if __name__=="__main__":
    verify_inputs()
    score()
