"""Build the optional source-data verification package with no external data or model outputs."""
import ast
from pathlib import Path
from .source_check import fingerprint
from distribution.package import ROOT,package

DIR=Path(__file__).parent
NAME="TabTS-external-rebuild-5.0-local"

def extract(file,names):
    raw=(ROOT/(file+".py")).read_text()
    nodes=ast.parse(raw).body
    wanted=set(names.split())
    content=[]
    for node in nodes:
        key=node.targets[0].id if isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name)else getattr(node,"name","")
        if key not in wanted:continue
        wanted.remove(key)
        content.append(ast.get_source_segment(raw,node))
    assert not wanted,(file,wanted)
    return "\n\n".join(content)+"\n\n"

def script(file,first):
    s=(ROOT/(file+".py")).read_text()
    return s[s.index(first):]

def build():
    common="""from pathlib import Path
from collections import Counter,defaultdict
from zipfile import ZipFile
from hashlib import sha256
import csv,sqlite3,json,re,math,os
HERE=Path(os.environ["TABTS_SOURCES"])

"""
    common+=extract("grading/guard","Checked")
    common+=extract("transfer/copies","ident value connect")
    common+=extract("relcheck/catalog","integrity")
    common+=extract("classic/universe/functions","save")
    common+=extract("refresh/records","HASHES GREEDY AGENT methods")
    common+=extract("alignmenttest/source","MAXSIZE FUNC records programs schema query stable").replace(
        "def stable(","def ordered(")
    common+='FUNC|={"strftime","date","time","datetime","unixepoch","julianday"}\n'
    common+=extract("relcheck/timed","stable").split("    with patch.object")[0]+"    return ordered(db,names,s)\n\n"
    common+=extract("refresh/dated","HASH digest corpus").replace(" digest("," file_sha(")
    common+=extract("classic/natural/execute","CALENDAR digest questions signature")
    common+=extract("local4/packet","dumps render")
    reductions="""from functools import lru_cache
from sqlglot import exp,parse_one
from sqlglot.errors import SqlglotError
from upstream import ident,schema,integrity,digest,stable
import sqlite3

"""
    reductions+=extract("alignmenttest/keys","fields relations")
    reductions+=extract("relcheck/reduce","conjunctions inspector")
    reductions+=extract("relcheck/catalog","examine")
    evidence="""from collections import defaultdict
from contextlib import closing,contextmanager
from hashlib import sha256
from random import Random
import csv,json,sqlite3
from upstream import schema,questions,connect,signature,digest,integrity,ident,stable
from source_bridge import BASE,OUT,WORK,checked,archive

"""
    evidence+=extract("exportqa/evidence","SEEDS LEVELS read")
    evidence+=script("exportqa/evidence","def columns(")
    assets={"upstream.py":common.encode(),"reductions.py":reductions.encode(),
            "source_bridge.py":(DIR/"source_bridge.py").read_bytes(),"external/evidence.py":evidence.encode(),
            "validate.py":(DIR/"source_check.py").read_bytes(),"README.md":(DIR/"SOURCE.md").read_bytes(),
            "requirements.txt":b"sqlglot==30.41.0\n"}
    for name in ("labels","conditional","packets","joins"):
        s=(ROOT/f"exportqa/{name}.py").read_text()
        for path in ("classic.natural.execute","classic.universe.functions","local4.packet"):
            s=s.replace("from "+path+" import ","from upstream import ")
        s=s.replace("from relcheck.reduce import","from reductions import")
        assets["external/"+name+".py"]=s.encode()
    distinct="from collections import Counter\nfrom .labels import group\nfrom .evidence import read,OUT\n"
    distinct+=extract("exportqa/distinct","representatives unique")
    assets["external/distinct.py"]=distinct.encode()
    names="inventory edges evidence protected triples joins join-programs".split()
    expected="".join(fingerprint(ROOT/f"results/exportqa/{k}.csv")+"  "+k+".csv\n" for k in names)
    assets["expected.sha256"]=expected.encode()
    for k,v in assets.items():
        if k.endswith(".py"):compile(v,k,"exec")
    package(NAME,assets)

if __name__=="__main__":build()
