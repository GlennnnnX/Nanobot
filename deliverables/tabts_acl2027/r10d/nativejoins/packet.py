"""Present every selected English request with only its schema and join skeleton."""
from contextlib import closing
from hashlib import sha256
from random import Random
from zipfile import ZipFile
import json
from .check import ROOT,read,connect,digest,columns
from .followup import load
from .count import compiler
from alignmenttest.keys import relations
from alignmenttest.source import schema

SESSIONS={"cedar":9601,"birch":9631,"maple":9643}
HERE=ROOT/"review/native65"

def inputs():
    archive,groups=read()
    choose={(r["db"],r["sql"])for r in load("final")if r["ordered"]=="0"}
    cases=[]
    with ZipFile(archive)as z:
        for name,rows in sorted(groups.items()):
            if not any(n==name for n,h in choose):continue
            with closing(connect(z.read(f"db-content/database/{name}/{name}.sqlite")))as db:
                names=schema(db)
                _,unique=relations(db,names)
                parse=compiler(db,names)
                for j,t,q in rows:
                    key=name,digest(q)
                    if key not in choose:continue
                    choose.remove(key)
                    p=parse(q)
                    tables=sorted({p.fact,*p.dimensions})
                    fields={x:[r[1].lower()for r in columns(db,x)]for x in tables}
                    single={x:sorted(c for a,c in unique if a==x)for x in tables}
                    links=sorted([f,d,k]for d,(k,f)in p.dimensions.items())
                    packet=dict(fact=p.fact,links=links,columns=fields,unique=single)
                    skeleton=sha256(json.dumps(packet,sort_keys=True).encode()).hexdigest()
                    cases.append((dict(db=name,sql=key[1],id=j,skeleton=skeleton),dict(packet,question=t)))
    assert len(cases)==202 and not choose
    return cases

def ordered(cases,label):
    stream=list(cases)
    Random(SESSIONS[label]).shuffle(stream)
    return {f"t{j:03}":(meta,p)for j,(meta,p)in enumerate(stream,1)}

def encode(e):
    return "".join(json.dumps(dict(case=k,**p),separators=(",",":"),ensure_ascii=False)+"\n"
                   for k,(_,p)in e.items()).encode()

def files():
    content=inputs()
    for label in SESSIONS:
        e=ordered(content,label)
        folder=HERE/label
        folder.mkdir(exist_ok=False)
        (folder/"questions.jsonl").write_bytes(encode(e))
        (folder/"task.md").write_bytes((HERE/"task.md").read_bytes())
        print(label,len(e),len(encode(e)),sha256(encode(e)).hexdigest())

if __name__=="__main__":files()
