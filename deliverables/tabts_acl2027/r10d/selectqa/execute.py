"""Run each frozen program in a child process with only selected tables and no external access."""
from collections import Counter,defaultdict
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Timer
import argparse,csv,gzip,json,os,subprocess,sys
import duckdb

from classic.t4.score import ROOT,read,grade
from classic.t4.shape import schemas,validate
from classic.t4.minimum import normalize
from guard import OPTIONS,Unsupported,extract,guard
from worlds import BASE,WORK,SEED
from run import SCHEMA,populations

HERE=BASE/"selectqa"
OUT=BASE/"results/selectqa"
ORDERS=("ASC","DESC")
NUMERIC=set("tinyint smallint integer bigint hugeint utinyint usmallint uinteger ubigint uhugeint decimal float double".split())

def jobs(block,source):
    ids={r["id"]for r in read(ROOT/"requests.jsonl")if r["source"]==source}
    if not block:
        for r in read(ROOT/"reference.jsonl"):
            if r["id"]in ids:
                yield dict(id=r["id"],uid=r["id"],tables=sorted(SCHEMA[source])),r["sql"]
        return
    loc=OUT/f"block{block}"
    archive=loc/"responses.jsonl.gz"
    assert sha256(archive.read_bytes()).hexdigest()==(loc/"SHA256SUMS").read_text().split()[0]
    plan=[x for x in read(HERE/"plan.jsonl")if x["block"]<=block]
    with gzip.open(archive,"rt")as f:
        for job,r in zip(plan,map(json.loads,f),strict=True):
            assert job["uid"]==r["uid"]
            if job["id"]in ids and job["block"]==block:yield job,r

def load(db,src,tables,variants,path):
    for t in tables:
        for j in (0,1,2):
            if j==2:
                p=ROOT/"tables"/src/(t+".csv")
            else:
                p=path/"temp.csv"
                with p.open("w",newline="")as f:
                    csv.writer(f,lineterminator="\n").writerows(variants[t][j])
            db.execute(f"CREATE TABLE v{j}_{t} ({SCHEMA[src][t]})")
            if p.stat().st_size:
                db.execute(f"COPY v{j}_{t} FROM ? (HEADER {str(j==2).upper()}, DELIMITER ',', NULL '!!NULL!!')",[str(p)])
            if j!=2:assert db.execute(f"SELECT * FROM v{j}_{t} ORDER BY rowid").fetchall()==variants[t][j]
    db.execute("SET enable_external_access=false")
    db.execute("SET lock_configuration=true")
    assert db.execute("""SELECT current_setting('enable_external_access'),
        current_setting('python_enable_replacements'),current_setting('lock_configuration')""").fetchone()==(False,False,True)

def query(db,stmt,i):
    alarm=Timer(8,db.interrupt)
    alarm.daemon=True
    alarm.start()
    try:
        result=db.execute(stmt)
        cols=[a[0]for a in result.description]
        fields=schemas()[i][0]
        if len(cols)!=len(fields)or set(cols)!=fields.keys():return "columns",None
        for k,typ,*_ in result.description:
            if typ.id not in ({"varchar"}if fields[k]=="text"else NUMERIC):return "types",None
        rows=result.fetchmany(2001)
        if len(rows)>2000:return "row_limit",None
        data=[dict(zip(cols,(float(v)if isinstance(v,Decimal)else v for v in row),strict=True))for row in rows]
        validate(i,data)
        if any(type(v)is str and len(v)>4096 for row in data for v in row.values()):return "text_limit",None
        return "submitted",data
    except duckdb.Error as e:return type(e).__name__,None
    except (ValueError,TypeError,OverflowError):return "values",None
    finally:
        alarm.cancel()
        alarm.join()

def world(db,tables,names,mask,order):
    for t in tables:
        j=2 if mask==-1 else mask>>names.index(t)&1
        db.execute(f"CREATE OR REPLACE VIEW {t} AS SELECT * FROM v{j}_{t} ORDER BY rowid {order}")

def score_group(src,tables,entries,variants,refs,golds):
    names=sorted(SCHEMA[src])
    result={}
    active={}
    with duckdb.connect(config=OPTIONS)as parser:
        parser.execute("SET lock_configuration=true")
        for row,raw in entries:
            u=row["uid"]
            r=result[u]=dict(uid=u,id=row["id"],status="allowed",mentioned=[],outcomes=[],values=[])
            try:
                stmt=raw if isinstance(raw,str)else extract(raw)
                r["mentioned"]=guard(parser,stmt,tables)
                active[u]=stmt
            except Unsupported as e:r["status"]=str(e)
            except (duckdb.Error,RecursionError,ValueError):r["status"]="parse"
    if not active:return result
    with TemporaryDirectory()as temp,duckdb.connect(config=dict(OPTIONS,enable_external_access=True))as db:
        load(db,src,tables,variants,Path(temp))
        for m in range(-1,1<<len(names)):
            for order in ORDERS:
                world(db,tables,names,m,order)
                for u,stmt in active.items():
                    r=result[u]
                    i=r["id"]
                    ref=refs[i]
                    gold=ref["answer"]if m<0 else golds[i][m]
                    status,data=query(db,stmt,i)
                    correct=grade(dict(keys=ref["keys"],answer=gold),data)
                    if u==i:assert correct and normalize(data)==normalize(gold),(i,m,order,status)
                    r["outcomes"].append("pass"if correct else status if data is None else "wrong")
                    r["values"].append(data)
    return result

def run(block,src):
    assert ROOT==BASE/"work.nosync/classic46/controller"
    work=WORK/f"runs{block}"
    work.mkdir(exist_ok=True)
    sel=defaultdict(list)
    for item,raw in jobs(block,src):sel[tuple(item["tables"])].append((item,raw))
    refs={r["id"]:r for r in read(ROOT/"reference.jsonl")}
    gold=json.loads((WORK/"expected"/(src+".json")).read_text())
    assert gold["seed"]==SEED and gold["tables"]==sorted(SCHEMA[src])
    variants=populations(src,SEED)
    acc={}
    for tables,items in sorted(sel.items()):
        assert set(tables)<=SCHEMA[src].keys()
        values=score_group(src,tables,items,variants,refs,gold["answers"])
        assert not values.keys()&acc.keys()
        acc.update(values)
    assert len(acc)==sum(map(len,sel.values()))
    target=work/(src+".json.gz")
    payload=json.dumps(acc,allow_nan=False,sort_keys=True,separators=(",",":")).encode()
    if target.exists():assert gzip.decompress(target.read_bytes())==payload
    else:
        target.with_suffix(".part").write_bytes(gzip.compress(payload,mtime=0))
        target.with_suffix(".part").replace(target)
    print(block,src,len(acc),sum(len(r["outcomes"])for r in acc.values()),Counter(r["status"]for r in acc.values()),flush=True)

if __name__=="__main__":
    assert __debug__ and sys.version_info[:2]==(3,11)and duckdb.__version__=="2.0.1"
    p=argparse.ArgumentParser()
    p.add_argument("block",type=int,choices=range(4),help="0 means reference controls")
    p.add_argument("--child",choices=sorted(SCHEMA))
    args=p.parse_args()
    if args.child:run(args.block,args.child)
    else:
        for src in sorted(SCHEMA):
            if (WORK/f"runs{args.block}"/(src+".json.gz")).exists():continue
            cmd=[sys.executable,"-PuB",__file__,str(args.block),"--child",src]
            paths=[ROOT,BASE/"classic/universe",HERE]
            env={"PYTHONPATH":os.pathsep.join(map(str,paths)),"PYTHONNOUSERSITE":"1","LC_ALL":"C"}
            with TemporaryDirectory()as tmp:
                subprocess.run(cmd,env=dict(env,TMPDIR=tmp,HOME=tmp),cwd=tmp,timeout=3600,check=True)
