"""Rerun the frozen retrieval design on reading inputs. Hold operations and targets fixed."""
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import fmean
from zipfile import ZipFile
import csv,json,os,shutil,subprocess,sys
import numpy as np

from .design import lexical
from .predict import fit
from .edition import ROOT,design

WORK=ROOT/"work.nosync/triage"
DEST=WORK/"revision50"
OUT=ROOT/"results/reading50"

def check():
    for line in (ROOT/"triage/reading.sha256").read_text().splitlines():
        digest,p=line.split("  ")
        assert sha256((ROOT/p).read_bytes()).hexdigest()==digest,p

def setup():
    check()
    with ZipFile(ROOT/"output/Classic400-v5.0-controller-local.zip")as z:
        z.extractall(DEST)
    space=DEST/"triage"
    space.mkdir(exist_ok=True)
    earlier=WORK/"graded"
    for k in ("declarations.csv","predict.py"):
        shutil.copyfile(earlier/"triage"/k,space/k)
    assert design()==(earlier/"triage/design.py").read_text()
    (space/"design.py").write_text(design())
    files=[s.split("  ")[1]for s in (earlier/"triage/manifest.txt").read_text().splitlines()]
    (space/"manifest.txt").write_text("".join(sha256((DEST/f).read_bytes()).hexdigest()+"  "+f+"\n"for f in files))
    shutil.copytree(WORK/"v50",DEST/"features",dirs_exist_ok=True)
    for module in ("design","predict"):
        subprocess.run([sys.executable,"-B","-m","triage."+module],cwd=DEST,check=True)
    assert (DEST/"inventory.csv").read_bytes()==(earlier/"inventory.csv").read_bytes()
    OUT.mkdir(exist_ok=True)
    shutil.copyfile(DEST/"results/triage/predictions.csv",OUT/"predictions.csv")

def read(f):
    with f.open()as h:return list(csv.DictReader(h))

def cross():
    old=WORK/"graded"
    def contents(path):
        return {q["id"]:q["prompt"]for q in map(json.loads,(path/"requests.jsonl").read_text().splitlines())}
    early,late=map(contents,(old,DEST))
    assert early.keys()==late.keys()
    for path in sorted((DEST/"results/triage").glob("*.npz")):
        with np.load(path)as z,np.load(old/"results/triage"/path.name)as y:
            for k in ("keys","tables","family","sql_group","declared","kept","named","flags"):
                assert np.array_equal(y[k],z[k])
            freq=Counter(z["sql_group"])
            w=np.array([1/freq[k]for k in z["sql_group"]])
            for op in sorted(set(z["family"])):
                train=z["family"]!=op
                texts=[(early if flag else late)[i]for i,flag in zip(z["keys"],train)]
                matrix=lexical(texts,train,w)
                assert np.allclose(matrix[train][:,train],y["lex_"+op][train][:,train])
                for lab in ("kept","named","declared"):
                    pred=fit(train,z[lab],w,matrix)
                    for i,scores in zip(z["keys"][~train],pred):
                        names=z["tables"]
                        ranking=sorted(range(len(names)),key=lambda j:(-round(scores[j],12),
                                 sha256(f"fixed-232/{path.stem}/{names[j]}".encode()).hexdigest()))
                        yield (i,lab),(" ".join(sorted(names[scores>=.5]))," ".join(names[ranking]))

def predictions(path):
    data={}
    for r in read(path):
        k=(r["method"],r["train"],r["id"])
        if r["budget"]=="k":
            data[(*k,"3")]=frozenset(r["rank"].split()[:3])
        else:
            data[(*k,"blind")]=frozenset(r["chosen"].split())
    return data

def compare():
    initial=predictions(ROOT/"results/graded/predictions.csv")
    revised=predictions(OUT/"predictions.csv")
    assert initial.keys()==revised.keys()
    for (i,lab),(choice,rank)in cross():
        for b,v in [("3",rank.split()[:3]),("blind",choice.split())]:
            initial["carry",lab,i,b]=initial["lex",lab,i,b]
            revised["carry",lab,i,b]=frozenset(v)
    meta={r["id"]:r for r in read(DEST/"inventory.csv")}
    gold={r["id"]:frozenset(r["kept"])for r in map(json.loads,(DEST/"audit/reductions.jsonl").read_text().splitlines())}
    policies=defaultdict(dict)
    for line in (ROOT/"results/switch/certificates.jsonl").read_text().splitlines():
        r=json.loads(line)
        policies[r["id"]][r["directory"]]=frozenset(r["tables"])
    assert len(policies)==133
    groups=defaultdict(list)
    for k,s in sorted(initial.items()):
        m,l,i,b=k
        t=revised[k]
        def both(a):return int(all(a|(target-gold[i])==target for target in policies[i].values()))
        groups[m,l,b].append(dict(id=i,family=meta[i]["family"],sql=meta[i]["sql_group"],
             first=int(s==gold[i]),last=int(t==gold[i]),cover1=int(gold[i]<=s),cover2=int(gold[i]<=t),
             up=int(s!=t==gold[i]),down=int(s!=t and s==gold[i]),change=int(s!=t),
             before=both(s)if i in policies else "",after=both(t)if i in policies else "",
             old=" ".join(sorted(s)),new=" ".join(sorted(t))))
    def store(name,rows):
        with (OUT/(name+".csv")).open("w")as h:
            c=csv.DictWriter(h,list(rows[0]),lineterminator="\n")
            c.writeheader()
            c.writerows(rows)
    summary=[]
    cases=[]
    for (m,l,b),rows in groups.items():
        assert len(rows)==len({r["id"]for r in rows})==400
        def macro(unit,field):
            cell=defaultdict(list)
            for r in rows:
                if r[field]!="":cell[r[unit]].append(r[field])
            return fmean(fmean(v)for v in cell.values())
        name=dict(method=m,train=l,budget=b)
        cases.extend(dict(**name,**x)for x in rows)
        for u in ("id","family","sql"):
            scores={j:macro(u,j)for j in "first last cover1 cover2 up down change before after".split()}
            summary.append(dict(**name,unit=u,**scores))
            if u=="family"and b=="blind"and l=="kept":print(m,*(round(x,4)for x in scores.values()))
    store("cases",cases)
    store("paired",summary)

if __name__=="__main__":
    setup()
    compare()
