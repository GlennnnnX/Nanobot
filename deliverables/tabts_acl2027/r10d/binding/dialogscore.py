"""Score the instruction-model sample against the same ranked tables as the other readers."""
from statistics import mean

from dialogue.cli import valid
from grounding.report import interval
from states.archive import read
from study.summary import load,write_csv
from .dialog import chosen,HERE
from .joint import scores
from .reorder import layouts
from .source import OUT


def check():
    plan=(HERE/"dialog.tsv").read_text().splitlines()
    assert len(plan)==len(set(x.split()[0]for x in plan))==2800
    ids=iter(plan)
    data=iter(read(OUT/"test-instruction.jsonl.gz"))
    for k in chosen():
        t=layouts(k,k["ranks"])
        answers={}
        clipped=invalid=0
        for v,rows in t.items():
            for q in (0,1):
                x=next(data)
                assert next(ids).split()==[x["uid"],k["uid"],v,str(q)]
                assert (x["group"],x["view"],x["q"])==(k["uid"],v,q)
                p=x["cells"]
                if x["status"]=="overflow":
                    assert x["n"]+160>4096 and not p and x["out"]==0
                    clipped+=1
                else:
                    assert x["status"]in ("stop","length")and 0<x["n"]<=3936 and 0<=x["out"]<=160
                    assert len(x["tokens"])==len(x["response"])==64
                assert p==[] or (len(p)==1 and valid(p,len(rows),len(rows[0]),False))
                answers[v,q]=p
                invalid+=int(not p)
        yield dict(uid=k["uid"],table=k["table"],overflows=clipped,invalid=invalid,**scores(t,k,answers))
    assert next(data,None)is next(ids,None)is None


def summary(data):
    keys={x["uid"]for x in data}
    all_scores=load(OUT/"test-values.csv")
    cells=load(OUT/"test-joint.csv")
    for output,records in (("value",all_scores),("cell",cells)):
        prefix=""if output=="value"else "cell_"
        sel=[z for z in records if z["uid"]in keys and z["method"]=="display"]
        for reader in ["qwen"]+sorted({x["reader"]for x in sel}):
            g=data if reader=="qwen"else [x for x in sel if x["reader"]==reader]
            assert len(g)==len({z["uid"]for z in g})==200
            row=dict(metric=output,reader=reader,tables=len(g))
            for field in "point source value order move separate all extra only_value only_order".split():
                v=[float(r[prefix+field])for r in g]
                row[field]=round(sum(v),8)
                row[field+"_avg"]=round(mean(v),8)
                if field in ("all","extra"):
                    lo,hi=interval(v)if min(v)<max(v)else ("","")
                    row[field+"_lo"],row[field+"_hi"]=lo,hi
            yield row


if __name__=="__main__":
    rows=list(check())
    result=list(summary(rows))
    write_csv(OUT/"test-instruction.csv",rows)
    write_csv(OUT/"test-instruction-rates.csv",result)
    print("overflows",sum(r["overflows"]for r in rows),"invalid including overflow",sum(r["invalid"]for r in rows))
    for x in result:
        print(*(x[k]for k in ("metric","reader","tables","source","value","order","move","separate","all","extra")))
