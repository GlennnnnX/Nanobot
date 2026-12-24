"""Collect entire catalogs from the pinned order-free Spider subset, without exposing joins to the reader."""
from contextlib import closing
from hashlib import sha256
from zipfile import ZipFile
import json
from .check import ROOT,OUT,save,read,digest,connect
from .followup import load
from .count import compiler
from alignmenttest.keys import fields,relations
from alignmenttest.source import schema

STAGE=ROOT/"work.nosync/cross_catalog"
def make():
    gold={(r["db"],r["sql"]):r for r in load("final")if r["ordered"]=="0"}
    archive,groups=read()
    questions=[]
    labels=[]
    catalogs={}
    roles={}
    with ZipFile(archive)as z:
        for name,rows in sorted(groups.items()):
            kept=[(i,t,q)for i,t,q in rows if (name,digest(q))in gold]
            if not kept:continue
            with closing(connect(z.read(f"db-content/database/{name}/{name}.sqlite")))as db:
                names=schema(db)
                links,_=relations(db,names)
                parse=compiler(db,names)
                attrs=fields(db,names)
                catalogs[name]={k:", ".join(c.replace(" ","_") for c in attrs[k])for k in sorted(attrs)}
                parents={a for (a,_),_ in links}
                children={b for _,(b,_)in links}
                roles[name]={k:[int(k in a)for a in (parents,children,parents&children)]for k in catalogs[name]}
                for j,t,q in kept:
                    h=digest(q)
                    r=gold[name,h]
                    p=parse(q)
                    named=sorted({p.fact,*p.dimensions})
                    required=r["complete"].split()
                    assert not required or (p.fact in required and all(
                        ((t,p.dimensions[t][0]),(p.fact,p.dimensions[t][1]))in links
                        for t in required if t!=p.fact))
                    assert len(named)==int(r["named"]) and set(required)<=set(named)<=set(catalogs[name])
                    questions.append(dict(source=name,id=str(j),prompt=t))
                    labels.append(dict(id=j,db=name,sql=h,prompt=sha256(t.encode()).hexdigest(),
                                  named=" ".join(named),kept=" ".join(sorted(required)),total=len(names)))
    assert len({r["id"]for r in labels})==len(labels)==324
    assert {(r["db"],r["sql"])for r in labels}==set(gold)and len(gold)==202
    assert all(" "not in k for ts in catalogs.values()for k in ts)
    STAGE.mkdir(exist_ok=True,parents=True)
    with ZipFile(STAGE/"queries.zip","w")as z:
        z.writestr("requests.jsonl","".join(json.dumps(row)+"\n"for row in questions))
        z.writestr("schema.json",json.dumps(catalogs))
        z.writestr("flags.json",json.dumps(roles))
    save(OUT/"catalog.csv",labels)
    print(len(catalogs),len(questions),len(gold),sum(r["total"]for r in labels),max(map(len,catalogs.values())))
if __name__=="__main__":make()
