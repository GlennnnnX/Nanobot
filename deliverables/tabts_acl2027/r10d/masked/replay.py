"""Measure the answer returned by six unmodified, previously submitted local parsers."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import csv,gzip,io,json,shutil,subprocess,sys
import duckdb
from classic.t4.score import ROOT,read
from classic.t4.rational import Reader
from classic.t4.questions import parse
from classic.t4.minimum import normalize
from classic.t4.worlds import load
from classic.t4.compare import result
from classic.t3.coverage import oracle
from adapter import SCHEMA,fill
from run import populations

BASE=Path(__file__).resolve().parents[1]
OUT=BASE/"results/masked"
WORK=BASE/"work.nosync/masked"
SEEDS=(8011,8017,6841)
ROLES=(("azure-pdm","bdg2","plant","machinery"),("rel-event","rel-stack","event","community"),
       ("rel-f1","rel-hm","race","retail"))
ORDERS=("ASC","DESC")

def check_files():
    for item in ("masked/plan.sha256","review/blind46/submissions.sha256","review/blind46b/submissions.sha256"):
        for line in (BASE/item).read_text().splitlines():
            h,p=line.split("  ")
            assert sha256((BASE/p).read_bytes()).hexdigest()==h

def inputs(src):
    records={x["id"]:x for x in read(ROOT/"requests.jsonl")if x["source"]==src}
    batch=defaultdict(lambda:defaultdict(list))
    for j in read(BASE/"selectqa/plan.jsonl"):
        if j["id"]in records:batch[tuple(j["tables"])][j["id"]].extend(j["arms"])
    for r in read(ROOT/"audit/minimum.jsonl"):
        if r["id"]in records:batch[tuple(r["tables"])][r["id"]].append(12)
    for i in records:assert sorted(a for g in batch.values()for a in g.get(i,[]))==list(range(13))
    return records,batch

def control(src,rows,questions):
    refs={x["id"]:x for x in read(ROOT/"reference.jsonl")}
    values={}
    problems={}
    with TemporaryDirectory()as folder,duckdb.connect(config={"threads":1,"python_enable_replacements":False})as db:
        load(db,Path(folder),src,{t:{"raw":r}for t,r in rows.items()})
        for direction in ORDERS:
            for t in rows:
                db.execute(f"CREATE OR REPLACE VIEW {t} AS SELECT * FROM raw_{t} ORDER BY rowid {direction}")
            data=rows if direction=="ASC"else {t:r[::-1]for t,r in rows.items()}
            engine=Reader(data)
            for i,q in questions.items():
                a=result(db,refs[i],refs[i]["sql"])
                b=engine.solve(parse(q))if i.startswith("q")else oracle(i,data)
                old=values.setdefault(i,a)
                if normalize(a)!=normalize(old)or normalize(a)!=normalize(b):
                    problems[i,direction]=[old,a,b]
    return dict(answers=values,problems=[(k,v)for k,v in problems.items()])

def encode(src,t,rows):
    buf=io.StringIO(newline="")
    writer=csv.writer(buf,lineterminator="\n")
    writer.writerow([k.split()[0]for k in SCHEMA[src][t].split(", ")])
    header=buf.tell()
    writer.writerows(rows)
    data=buf.getvalue().encode()
    return data,len(data)-header

def trial(src,script,records,tables,seconds):
    with TemporaryDirectory()as tmp:
        wd=Path(tmp)
        target=wd/"input"
        target.mkdir()
        for s in SCHEMA:
            d=target/"tables"/s
            d.mkdir(parents=True)
            for t in SCHEMA[s]:
                (d/(t+".csv")).write_bytes(tables[t]if s==src else encode(s,t,[])[0])
        (target/"requests.jsonl").write_text("".join(json.dumps(q)+"\n"for q in records))
        shutil.copyfile(script,wd/"solve.py")
        try:
            run=subprocess.run([sys.executable,"-IB","solve.py"],cwd=wd,env={"HOME":tmp,"TMPDIR":tmp,"LC_ALL":"C"},
                               stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=seconds)
        except subprocess.TimeoutExpired:
            return 124,{},f"batch timeout at {seconds}s"
        answers={}
        if (wd/"blind.jsonl").exists():
            for r in read(wd/"blind.jsonl"):
                assert r["id"]not in answers
                answers[r["id"]]=r["answer"]
        assert answers.keys()<={q["id"]for q in records}
        return run.returncode,answers,run.stdout.decode(errors="replace").replace(tmp,"<work>")[-600:]

def perform(src,seed,rows,records,batches):
    a,b,p,q=next(x for x in ROLES if src in x[:2])
    for step,direction in enumerate(ORDERS):
        d=rows if not step else {t:r[::-1]for t,r in rows.items()}
        serial={t:encode(src,t,r)for t,r in d.items()}
        for k,(names,items)in enumerate(sorted(batches.items())):
            print(src,seed,direction,k,len(items),flush=True)
            selected={t:d[t]for t in names}
            costs=dict(rows=sum(len(x)for x in selected.values()),
                       cells=sum(len(v)*len(SCHEMA[src][t].split(","))for t,v in selected.items()),
                       bytes=sum(serial[t][1]for t in names))
            completed=fill(src,selected)
            for mode in ("fill","empty"):
                data={t:serial[t][0] if t in selected else encode(src,t,completed[t]if mode=="fill"else [])[0]for t in d}
                for reader,dir_name,name in (("a","blind46",p),("b","blind46b",q)):
                    program=BASE/"review"/dir_name/name/"solve.py"
                    subset=[v for i,v in records.items()if i in items]
                    code,answers,console=trial(src,program,subset,data,600 if seed==6841 else 180)
                    yield dict(source=src,seed=seed,direction=direction,batch=k,tables=names,arms=dict(items),
                               mode=mode,reader=reader,code=code,answers=answers,console=console if code else "",**costs)

def run():
    assert __debug__ and sys.version_info[:2]==(3,11)and duckdb.__version__=="2.0.1"
    check_files()
    for seed in SEEDS:
        for src in sorted(SCHEMA):
            dest=WORK/f"{seed}-{src}.json.gz"
            if dest.exists():continue
            records,batches=inputs(src)
            rows={t:v[0]for t,v in populations(src,seed).items()}
            refs=control(src,rows,records)
            if seed==6841:
                exp={q["id"]:q["answer"]for q in read(WORK.parent/"readers46/expected.jsonl")}
                assert all(normalize(x)==normalize(exp[i])for i,x in refs["answers"].items())
            print(src,seed,len(batches),"batches","gold flags",len(refs["problems"]),flush=True)
            runs=list(perform(src,seed,rows,records,batches))
            assert len(runs)==len(batches)*8
            print(src,seed,"exits",sum(bool(r["code"])for r in runs))
            payload=json.dumps(dict(runs=runs,**refs),allow_nan=False,sort_keys=True).encode()
            dest.with_suffix(".part").write_bytes(gzip.compress(payload,mtime=0))
            dest.with_suffix(".part").replace(dest)

if __name__=="__main__":run()
