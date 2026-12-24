"""Membership-only transfer using the directories in two differently dated F1 releases."""
from collections import Counter
from contextlib import closing
from datetime import date
from hashlib import file_digest,sha256
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import csv,json,sqlite3
import duckdb
from classic.t4.minimum import disjoint
from classic.t4.metrics import incompatible
from classic.t4.compare import order,result
from classic.t4.worlds import load
from classic.grade import grade
from domain import BASE,OUT,WORK,SCHEMA,ROLES,queries,compute,guarded

SRC="rel-f1"
DIRS=ROLES[SRC]
CUTOFF=date(2017,9,17)
FIELDS={"drivers":"forename,surname","constructors":"name"}
OLD="79770caf966707e35516fa566e24b40ae515c74ec1ec4631235245645b87b24d"

def digest(p):
    with p.open("rb")as h:return file_digest(h,"sha256").hexdigest()

def earlier():
    path=BASE/"work.nosync/bird/formula_1.sqlite"
    assert digest(path)==OLD
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True))as db:
        db.execute("PRAGMA trusted_schema=OFF")
        last=db.execute("SELECT max(date) FROM races WHERE raceId IN (SELECT raceId FROM results)").fetchone()[0]
        assert last==CUTOFF.isoformat()
        return {t:list(db.execute(f"SELECT {t[:-1]}Ref,{FIELDS[t]} FROM {t}"))for t in DIRS}

def later():
    hashes={r["mirror"]:r["sha256"]for r in csv.DictReader((BASE.parent/"results/replay_inputs.csv").open())}
    rows={}
    refs={}
    with duckdb.connect(config={"threads":1})as db:
        for t,spec in SCHEMA[SRC].items():
            key="rel-f1/db/db/"+t+".parquet"
            f=BASE.parents[1]/"data_v2.nosync/raw"/key
            assert digest(f)==hashes[key]
            sql=", ".join(b.split()[0]for b in spec.split(", "))
            if t in DIRS:sql+=","+t[:-1]+"_ref"
            sql=sql.replace("_","")
            a=db.execute(f"SELECT {sql} FROM read_parquet(?)",[str(f)]).fetchall()
            if t in DIRS:
                refs[t]={z[0]:z[-1]for z in a}
                a=[z[:-1]for z in a]
            if t=="races":a=[(i,d.date(),y)for i,d,y in a]
            rows[t]=a
    return rows,refs

def masks(raw,refs,early,u):
    entries=raw[u]
    col=DIRS.index(u)+1
    values={i:tuple(s)for i,*s in entries}
    old={k:tuple(s)for k,*s in early[u]}
    assert len(old)==len(early[u])==len(set(old.values()))
    assert len(values)==len(entries)==len(set(values.values()))==len(set(refs.values()))
    assert all(all(z is not None for z in t)for t in entries+early[u])
    days={i:d for i,d,_ in raw["races"]}
    results=raw["results"]
    window=[r for r in results if 2000<=days[r[0]].year<2023]
    assert max(days[r[0]]for r in results)==date(2023,7,30)
    assert {r[col]for r in results}<=values.keys()
    history={r[col]for r in results if days[r[0]]<=CUTOFF}
    active={r[col]for r in window}
    absent={i for i in values if refs[i]not in old}
    present=values.keys()-absent
    labels=set(old.values())
    opts=dict(current=entries,
              aligned=[t for t in entries if t[0]in present],
              relabel=[(i,*old[refs[i]])for i in values if i in present],
              byname=[t for t in entries if values[t[0]] in labels],
              seen=[t for t in entries if t[0]in history])
    for seed in range(7867,7891):
        lost=set(Random(f"{seed}-{u}").sample(sorted(values),len(absent)))
        opts[f"r{seed}"]=[t for t in entries if t[0]not in lost]
    desc=[]
    for mode,rows in opts.items():
        ids={t[0]for t in rows}
        assert len(rows)==len(ids)
        desc.append(dict(directory=u,mode=mode,earlier=len(old),current=len(entries),
                         active=len(active),present=len(ids),absent_active=len(active-ids),
                         absent_prior=len(history-ids),absent_legacy_refs=len(old.keys()-set(refs.values())),
                         relabeled=sum(old[refs[i]]!=values[i]for i in present),
                         facts=len(window),excluded=sum(t[col]not in ids for t in window)))
    return opts,desc

def gaps(data):
    day={r:d for r,d,y in data["races"]}
    key=lambda x:2000<=day[x[0]].year<2023
    res=Counter(t[:3]for t in data["results"]if key(t))
    qual=Counter(t[:3]for t in data["qualifying"]if key(t))
    return dict(nonunique_results=sum(v!=1 for v in res.values()),
                duplicate_grid=sum(v!=1 for v in qual.values()),
                missing_grid_result=sum(v for k,v in qual.items()if k not in res))

def measure(db,raw,u,mode,rows,items):
    data=dict(raw,**{u:rows})
    records={i:{}for i in items}
    for side in ("ASC","DESC"):
        b=data if side=="ASC"else {t:r[::-1]for t,r in data.items()}
        for t in raw:
            pre=mode if t==u else "fixed"
            db.execute(f"CREATE OR REPLACE VIEW {t} AS SELECT * FROM {pre}_{t} ORDER BY rowid {side}")
        cache={}
        for i,(s,q,r,a,m)in items.items():
            sqls=dict(full=r["sql"],short=a["sql"],guard=guarded(s,a,u))
            if "results"not in a["kept"]:
                token="FROM qualifying"
                assert sqls["guard"].count(token)==1
                sqls["grid"]=sqls["guard"].replace(token,
                    "FROM (SELECT g.* FROM qualifying g SEMI JOIN results z USING (race_id,driver_id,constructor_id))")
            outputs={sql:result(db,r,sql)for sql in set(sqls.values())}
            record=records[i]
            for k,sql in sqls.items():record[k+side]=outputs[sql]
            record["python"+side]=order(r,compute(s,q,b,u,cache))
    return records

def analyze(items,u,mode,raw,before):
    for i,(s,q,r,a,m)in items.items():
        entry=raw[i]
        old=before[i]["fullASC"]
        ref=entry["fullASC"]
        common=entry["fullDESC"]==ref and before[i]["fullDESC"]==old
        n=len(ref)
        equal=len(old)==n and n>0
        def passes(tag):
            return int(common and all(grade(dict(answer=ref,keys=r["keys"]),entry[tag+d])for d in ("ASC","DESC")))
        yield dict(id=i,sql_group=m["sql_group"],family=s.op,directory=u,mode=mode,
                   extra=int(u not in a["kept"]),requires_grid_check=int("gridASC"in entry),
                   stable=int(common),python=int(entry["pythonASC"]==ref==entry["pythonDESC"]),
                   old_n=len(old),new_n=n,disjoint=int(common and disjoint(old,ref)),
                   both=int(bool(common and old and ref and disjoint(old,ref))),
                   same_n=int(common and equal and disjoint(old,ref)),
                   numeric=int(common and equal and incompatible(old,ref)),
                   dropped=passes("short"),guard=passes("guard"),
                   verified=passes("grid"if"gridASC"in entry else "guard"))

def write(name,rows):
    dst=OUT/(name+".csv")
    with dst.with_suffix(".part").open("w")as f:
        w=csv.DictWriter(f,list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    dst.with_suffix(".part").replace(dst)

def main():
    assert __debug__ and duckdb.__version__=="2.0.1"
    assert digest(BASE/"switch/archive.md")== (BASE/"switch/archive.sha256").read_text().split()[0]
    raw,refs=later()
    early=earlier()
    items=dict(queries(SRC))
    print(gaps(raw))
    info=[]
    results=[]
    home=WORK/"vintages"
    home.mkdir(exist_ok=True)
    for u in DIRS:
        opts,desc=masks(raw,refs[u],early,u)
        print(desc[1])
        info+=desc
        payload={t:{"fixed":v}for t,v in raw.items()}
        payload[u]=opts
        with TemporaryDirectory()as tmp,duckdb.connect(config={"threads":1,"python_enable_replacements":False})as db:
            load(db,Path(tmp),SRC,payload)
            for mode,rows in opts.items():
                path=home/(u+"-"+mode+".json")
                if not path.exists():
                    entry=measure(db,raw,u,mode,rows,items)
                    path.with_suffix(".part").write_text(json.dumps(entry,sort_keys=True,allow_nan=False))
                    path.with_suffix(".part").replace(path)
                entry=json.loads(path.read_text())
                if mode=="current":before=entry
                test=list(analyze(items,u,mode,entry,before))
                results+=test
                print(u,mode,len(test),sum(v["disjoint"]for v in test),sum(v["python"]for v in test),
                      sum(v["verified"]for v in test),flush=True)
    assert len(info)==58 and len(results)==58*67
    write("releases",info)
    write("mixed",results)

if __name__=="__main__":main()
