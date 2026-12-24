"""Package the unchanged-reference study with only local indicator tables."""
from .upstream import DIR,ROOT,extract,package

def build():
    lib="""from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
import csv,sqlite3,json,math,re

"""
    lib+=extract("grading/guard","Checked")
    lib+=extract("transfer/copies","ident value connect")
    lib+=extract("relcheck/catalog","integrity")
    lib+=extract("classic/universe/functions","save")
    lib+=extract("alignmenttest/source","MAXSIZE FUNC schema query stable").replace("def stable(","def ordered(")
    lib+='FUNC|={"strftime","date","time","datetime","unixepoch","julianday"}\n'
    lib+=extract("relcheck/timed","stable").split("    with patch.object")[0]+"    return ordered(db,names,s)\n\n"
    lib+=extract("classic/natural/execute","CALENDAR digest signature")
    lib+=extract("exportqa/evidence","columns restore result").replace("def restore(","@contextmanager\ndef restore(")
    lib+="from functools import lru_cache\nfrom sqlglot import exp,parse_one\nfrom sqlglot.errors import SqlglotError\n\n"
    lib+=extract("alignmenttest/keys","fields relations")
    lib+=extract("relcheck/reduce","conjunctions inspector")
    driver=(DIR/"native_check.py").read_text()+"\n"+extract("classic/release/source_check","fingerprint")
    driver+='if __name__=="__main__":main()\n'
    assets={"nativejoins/lib.py":lib.encode(),"nativejoins/__init__.py":b"","validate.py":driver.encode(),
            "requirements.txt":b"duckdb==2.0.1\nsqlglot==30.41.0\n","README.md":(DIR/"NATIVE.md").read_bytes()}
    for name in ("check","count","star","one","followup","tests","report","packet","reading","meaning",
                 "calendar","caldemo","paired","calsum","catalog"):
        s=(ROOT/("nativejoins/"+name+".py")).read_text()
        for path in ("relcheck.reduce","relcheck.catalog","classic.natural.execute","classic.universe.functions",
                     "exportqa.evidence","transfer.copies","alignmenttest.source","alignmenttest.keys","relcheck.timed"):
            s=s.replace("from "+path+" import ","from .lib import ")
        if name=="catalog":s=s.replace('ROOT/"work.nosync/cross_catalog"','OUT/"catalog"')
        if name=="check":
            s=s.replace("import duckdb","import os\nimport duckdb")
            s=s.replace('ROOT/"work.nosync"','Path(os.environ["TABTS_SOURCES"])')
            s=s.replace('ROOT/"results/nativejoins"','Path(os.environ["TABTS_NATIVE_OUTPUT"])')
        if name in ("check","star","followup"):
            pos=s.index('    for line in (ROOT/"nativejoins/')
            s=s[:pos]+"    # This extraction is verified by validate.py.\n"+s[s.index("\n    ",s.index("        assert sha256",pos))+1:]
        assets["nativejoins/"+name+".py"]=s.encode()
    assets["generalize/transfer_inputs.sha256"]=(ROOT/"generalize/transfer_inputs.sha256").read_bytes()
    for k in ("plan","star","followup","calendar","paired","catalog"):
        for suffix in (".md",".sha256"):
            assets["record/"+k+suffix]=(ROOT/("nativejoins/"+k+suffix)).read_bytes()
    for sub in ("task.md","design.md","frozen.sha256","submissions.sha256",
                *(label+"/"+k for label in ("cedar","birch","maple")for k in ("review.md","responses.jsonl"))):
        path="review/native65/"+sub
        assets[path]=(ROOT/path).read_bytes()
    for p in (ROOT/"results/nativejoins").glob("*.csv"):
        assets["indicators/"+p.name]=p.read_bytes()
    for k,v in assets.items():
        if k.endswith(".py"):compile(v,k,"exec")
    package("TabTS-native-5.0-local",assets)

if __name__=="__main__":build()
