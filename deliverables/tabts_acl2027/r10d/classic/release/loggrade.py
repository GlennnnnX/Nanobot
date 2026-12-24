"""Grade private raw response logs. No solver-supplied status, score, command or code."""
from collections import Counter
from pathlib import Path
from statistics import fmean
import argparse,csv,json
from . import dispatch,practice,score,select
from .score import ROOT,read,average

def score_log(rows,mode,split=None,plan=None):
    if mode not in ("selection","practice","panel"):raise ValueError("mode")
    key="ticket"if mode=="panel"else "id"
    if mode=="panel":
        if split not in score.SPLITS or plan not in score.PLANS:raise ValueError("missing plan")
        points,edges=score.cases(ROOT,split,plan)
        expected={p["ticket"]:p["id"]for p in points}
    else:
        if split or plan:raise ValueError("unexpected split or plan")
        expected={q["id"]:q["id"]for q in read(ROOT/"requests.jsonl")}
    if any(type(x)is not dict or set(x)!={key,"raw"}or
           type(x[key])is not str or type(x["raw"])is not str for x in rows):
        raise ValueError("expected private identifier and raw reply string")
    if Counter(x[key]for x in rows)!=Counter(expected.keys()):
        raise ValueError("each routing identifier must occur exactly once")
    packets=dict(dispatch.tasks(ROOT,"selection"))if mode=="selection"else None
    answers=[]
    statuses={}
    for row in rows:
        route=row[key]
        uid=expected[route]
        packet=packets[uid]if packets is not None else {"task":dispatch.ANSWER}
        record,tag=dispatch.reply(uid,packet,row["raw"])
        statuses[route]=tag
        answers.append(dict(ticket=route,answer=record["answer"])if mode=="panel"else record)
    counts=Counter(statuses.values())
    totals=dict(submitted=counts["submitted"],abstained=counts["abstain"],invalid=counts["invalid"])
    assert sum(totals.values())==len(expected)
    if mode=="selection":
        metrics=select.evaluate(ROOT,answers)
        with (ROOT/"inventory.csv").open()as f:meta=list(csv.DictReader(f))
        for unit,group in metrics.items():
            for tag in ("invalid","abstain","submitted"):
                rate=average([(r,int(statuses[r["id"]]==tag))for r in meta],unit)
                group[tag+"_rate"]=fmean(rate.values())
    elif mode=="practice":
        metrics=practice.evaluate(ROOT,answers)
        gold={r["id"]:r for r in read(ROOT/"reference.jsonl")}
        hits={x["id"]:score.grade(gold[x["id"]],x["answer"])for x in answers}
        with (ROOT/"inventory.csv").open()as f:meta=list(csv.DictReader(f))
        for unit in ("family","sql_group","answer_group","source"):
            metrics[unit+"_macro"]=fmean(average([(r,hits[r["id"]])for r in meta],unit).values())
    else:
        metrics=score.evaluate(points,edges,answers)
    return dict(n=len(rows),**totals,metrics=metrics),statuses

def tests():
    def raw(uid,v):return dict(id=uid,raw=json.dumps(v,allow_nan=False))
    refs=read(ROOT/"reference.jsonl")
    records=[raw(r["id"],r["answer"])for r in refs]
    expected,flags=score_log(records,"practice")
    assert expected["submitted"]==expected["metrics"]["right"]==400
    row=refs[0]["answer"][0]
    bad=[{},{"wrong":1},dict(row,extra=0),dict(row,entity=[]),dict(row,early_n=False),dict(row,late_mean="2")]
    records[0]["raw"]=json.dumps([row,row])
    for j,v in enumerate(bad,1):
        # Copy the correct fields for this case to test one malformed aspect at a time below.
        assert dispatch.reply(refs[0]["id"],{"task":dispatch.ANSWER},json.dumps([v]))[1]=="invalid"
        records[j]["raw"]="[{}]"
    records[7]["raw"]="null"
    records[8]["raw"]="[]"
    records[9]["raw"]=json.dumps([dict(refs[9]["answer"][0],n=0)])
    result,flags=score_log(records,"practice")
    assert result["invalid"]==7 and result["abstained"]==1 and result["submitted"]==392
    assert result["metrics"]["right"]==390 and result["metrics"]["null_outputs"]==8
    sel=[raw(q["id"],q["kept"])for q in read(ROOT/"audit/reductions.jsonl")]
    for j,v in enumerate(("null","[]","no",'["unknown"]')):sel[j]["raw"]=v
    report,flags=score_log(sel,"selection")
    assert (report["invalid"],report["submitted"],report["abstained"])==(2,397,1)
    assert report["metrics"]["id"]["exact"]==.99 and report["metrics"]["id"]["invalid_rate"]==2/400
    for wrong in (sel[:-1],sel[:-1]+sel[:1],[dict(sel[0],status="submitted")]+sel[1:]):
        try:score_log(wrong,"selection")
        except ValueError:pass
        else:raise AssertionError("malformed controller log")
    points,edges=score.cases(ROOT,"other","fixed")
    trials=[dict(ticket=x["ticket"],raw=json.dumps(x["answer"]))for x in points]
    result,flags=score_log(trials,"panel","other","fixed")
    assert result["submitted"]==result["metrics"]["right"]==len(trials)
    assert result["metrics"]["separated_question_macro"]==1
    trials[0]["raw"]="[{}]"
    trials[1]["raw"]="null"
    result,_=score_log(trials,"panel","other","fixed")
    assert result["abstained"]==result["invalid"]==1 and result["metrics"]["right"]==len(points)-2
    print("Raw reply checks passed in selection, practice and panel modes.",flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=["selection","practice","panel"])
    p.add_argument("file",type=Path)
    p.add_argument("--split",choices=score.SPLITS)
    p.add_argument("--plan",choices=score.PLANS)
    p.add_argument("--statuses",type=Path)
    args=p.parse_args()
    report,status=score_log(read(args.file),args.mode,args.split,args.plan)
    if args.statuses:
        with args.statuses.open("x")as f:json.dump(status,f,indent=2)
    print(json.dumps(report,indent=2))
