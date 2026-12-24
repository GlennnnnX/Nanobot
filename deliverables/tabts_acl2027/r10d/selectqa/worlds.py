"""Build gold at seed 6841 without consulting any selected tables or model predictions."""
from pathlib import Path
import json,sys
import duckdb
from run import SCHEMA,block
from solve import parse,derive
from classic.t4.score import ROOT,read
from classic.t4.minimum import normalize

BASE=Path(__file__).resolve().parents[1]
WORK=BASE/"work.nosync/selectqa"
SEED=6841

def main():
    assert __debug__ and sys.version_info[:2]==(3,11) and duckdb.__version__=="2.0.1"
    assert ROOT==BASE/"work.nosync/classic46/controller"
    dest=WORK/"expected"
    dest.mkdir(parents=True,exist_ok=True)
    cases={q["id"]:(q["source"],parse(q)if q["id"].startswith("q")else None)
           for q in read(ROOT/"requests.jsonl")}
    sql={q["id"]:q["sql"] for q in read(ROOT/"reference.jsonl")}
    zero={q["id"]:normalize(q["answer"]) for q in read(WORK.parent/"readers46/expected.jsonl")}
    assert cases.keys()==sql.keys()==zero.keys()and len(cases)==400
    n=0
    for src in sorted(SCHEMA):
        stmt={i:s for i,s in sql.items()if cases[i][0]==src}
        file=dest/(src+".json")
        if file.exists():
            p=json.loads(file.read_text())
            assert p["source"]==src and p["seed"]==SEED and p["tables"]==sorted(SCHEMA[src])
        else:
            p=block(src,SEED,stmt)
            q=derive(cases,SEED,src)
            if p["problems"] or p["answers"]!=q["answers"]:
                (WORK/(src+"-check.json")).write_text(json.dumps([p,q],allow_nan=False))
                bad=[(i,k)for i,v in p["answers"].items()for k,x in enumerate(v)if x!=q["answers"][i][k]]
                raise ValueError(src,p["problems"][:3],bad[:8])
        assert p["answers"].keys()==stmt.keys()and not p["problems"]
        for i,v in p["answers"].items():
            assert len(v)==1<<len(p["tables"])and normalize(v[0])==zero[i]
            n+=len(v)
        file.with_suffix(".part").write_text(json.dumps(p,allow_nan=False,sort_keys=True)+"\n")
        file.with_suffix(".part").replace(file)
        print(src,n,"gold checks passed",flush=True)
    assert n==10640

if __name__=="__main__":main()
