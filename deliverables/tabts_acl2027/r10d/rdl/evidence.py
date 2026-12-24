"""One lower set for each policy. Unobserved effects are never negative labels."""
from collections import Counter,defaultdict
from pathlib import Path
import sys
from .source import DOMAINS,read,save

POLICIES = ("empty","partials","partials_nonempty","deletion","safe_deletion","rotation",
            "rotation_nonempty","safe_both","nonempty","either")
CUTS=("empty","0","1","2","3","4","one","half")

def collect(folder):
    detail=[]
    summary=[]
    for db,n in DOMAINS.items():
        def load(tag):return read(folder/(db+"-"+tag+".csv"))
        keys=load("keys")
        edges=load("edges")
        assert all(int(r["badkey"])==0 for r in keys)
        tables={r["table"] for r in keys}
        assert all(r["child"] in tables and r["parent"] in tables for r in edges)
        clean=int(all(r["pre"]=="0" for r in edges))
        data=defaultdict(list)
        for stage in ("panel","rotate"):
            tests=load(stage)
            assert all(r["db"]==db for r in tests)
            for r in tests:
                assert (r["cut"] in CUTS[:6])==(stage=="panel")
                data[r["id"]].append(r)
            counts=Counter(r["status"] for r in tests)
            assert set(counts)<={"ok","unstable","skip"}
            summary.append(dict(db=db,stage=stage,trials=len(tests),ok=counts["ok"],unstable=counts["unstable"],
                                skipped=counts["skip"],changed=sum(r["change"]=="1" for r in tests),
                                nonempty=sum(r["change"]==r["both_nonempty"]=="1" for r in tests)))
        assert len(data)==n
        for uid,rs in data.items():
            first=rs[0]
            upper=set(first["named"].split())
            assert upper<=tables
            assert Counter((r["table"],r["cut"]) for r in rs)==Counter((t,c) for t in upper for c in CUTS)
            lower={p:set() for p in POLICIES}
            for r in rs:
                assert all(first[k]==r[k] for k in ("db","sql","base","limited"))
                assert r.get("named",first["named"])==first["named"]
                if r["change"]!="1":continue
                assert r["status"]==r["base"]=="ok"
                nonempty=r["both_nonempty"]=="1"
                rot=r["cut"] in CUTS[-2:]
                safe=rot or r["new_orphan"]==r["unknown"]=="0"
                flags=(r["cut"]=="empty",not rot and r["cut"]!="empty",not rot and r["cut"]!="empty" and nonempty,
                       not rot,not rot and safe,rot,rot and nonempty,safe,nonempty,True)
                for p,flag in zip(POLICIES,flags,strict=True):
                    if flag:lower[p].add(r["table"])
            assert lower["deletion"]|lower["rotation"]==lower["either"]<=upper
            assert lower["safe_deletion"]|lower["rotation"]==lower["safe_both"]<=lower["either"]
            detail.append(dict(id=uid,db=db,sql=first["sql"],kind=first["kind"],limited=first["limited"],
                    stable=int(first["base"]=="ok"),clean=clean,named=first["named"],
                    **{p:" ".join(sorted(ts)) for p,ts in lower.items()}))
    # This check is needed for the exact interval averages below.
    assert len(detail)==len({(r["db"],r["sql"]) for r in detail})==404
    return detail,summary

def panels(folder):
    detail,summary=collect(folder)
    save(folder/"lower.csv",detail)
    save(folder/"status.csv",summary)
    rows=[]
    for key,group in groups(detail):
        for p in POLICIES:
            rows.append(dict(group=key,policy=p,items=len(group),stable=sum(int(r["stable"]) for r in group),
                    named=sum(len(r["named"].split()) for r in group),
                    witnessed=sum(len(r[p].split()) for r in group),
                    complete=sum(r[p]==r["named"] for r in group),none=sum(not r[p] for r in group)))
    save(folder/"evidence.csv",rows)
    for r in rows[:len(POLICIES)]:print(r["policy"],r["complete"],r["witnessed"],r["none"])

def groups(detail):
    yield "all",detail
    for db in DOMAINS:yield db,[r for r in detail if r["db"]==db]
    yield "multi",[r for r in detail if len(r["named"].split())>1]
    yield "no_limit",[r for r in detail if r["limited"]=="0"]
    yield "clean",[r for r in detail if int(r["clean"])]
    yield "clean_no_limit",[r for r in detail if int(r["clean"]) and r["limited"]=="0"]
    yield "stable",[r for r in detail if int(r["stable"])]

if __name__=="__main__":panels(Path(sys.argv[1]))
