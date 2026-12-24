"""Only public inputs are needed to construct and encode every catalog placement."""
from hashlib import sha256
from zipfile import ZipFile
from classic.release.access import interpret
from local4.packet import dumps
from .features import variants
from .build import ROOT,GRID
from triage.repeat import pairs

MENTION="The table named {table} is part of this database. For each report, use the information specified in the request. Treat this catalog note as a description of the available tables. It imposes no additional restrictions on any result in the analysis."
DATES="The date of a race is the date printed for that race. For calendar analyses, match the race listed in each result to its date using the race identifier. Each result has one match. A race may have several different results."
UNIQUE="The qualifying table stores at most one row per driver and race. Each entry includes the qualifying position. Race and driver identify a qualifying row, which also lists a team. No two drivers may share a qualifying position in one race."
NOTES=dict(dates=DATES,schema=UNIQUE,definition=GRID.strip())
WORK=ROOT/"work.nosync/triage/catalog"

def placements():
    which={x["endpoint"]for x,v in variants()if v["original"]!=v["gloss"]}
    assert len(which)==19 and UNIQUE.count("qualifying")==GRID.count("qualifying")==4
    for (kind,i,*_),_,p in pairs():
        if kind!="core50":continue
        q=p["prompt"]
        s=p["source"]
        spec=interpret(s,q)
        yield i,dict(kind="original",table="",source=s,prompt=q)
        for t in p["schema"]:
            extra=MENTION.format(table=t)
            text=q+" "+extra
            assert len(extra.split())==41 and interpret(s,text)==spec
            yield i,dict(kind="mention",table=t,source=s,prompt=text)
        if i in which:
            assert spec.src=="rel-f1"and spec.field!="position gain"
            for tag,note in NOTES.items():
                assert len(note.split())==41
                yield i,dict(kind=tag,table="",source=s,prompt=q+" "+note)

def cases():
    rows={}
    for i,x in placements():
        if x["kind"]in ("original","definition"):continue
        u=sha256(x["prompt"].encode()).hexdigest()
        row=dict(id=u,source=x["source"],prompt=x["prompt"])
        assert rows.setdefault(u,row)==row
    assert len(rows)==1732+38
    return [rows[u]for u in sorted(rows)]

if __name__=="__main__":
    assert __debug__
    data=cases()
    WORK.mkdir(exist_ok=True)
    with ZipFile(ROOT/"output/Classic400-v5.0-selection-local.zip")as src,ZipFile(WORK/"inputs.zip","w")as f:
        f.writestr("schema.json",src.read("schema.json"))
        f.writestr("requests.jsonl","".join(dumps(r)+"\n"for r in data))
    print(len(data),"prompts")
