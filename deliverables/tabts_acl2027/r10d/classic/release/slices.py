"""Review the full record interpreter independently of the projection plans.

Only for the pinned routines in this release. See SLICES.md for the proof rules.
"""
from collections import Counter
from functools import cache
from hashlib import sha256
import ast
import csv
import inspect
import json
from pathlib import Path

from classic.t3 import coverage
from classic.t4 import reader, rational, records
from classic.t4.questions import parse
from classic.t4.score import ROOT
import domain

# Guards against silently applying a hand-checked rule to a different implementation.
PIN = {
    records:"050438c1e2782e28bca3c1e22082b2434792c797bb060975e755b52d5325acde",
    reader:"9a390228fe6da5288df4aae1e38e9b00ce5d2a4faea662a4df21406f0fef42ba",
    rational:"9d845c74a17802840c993fe358fd1de32f51e53823a459c47c782a9122a048e7",
    coverage:"86415747525edd995f841561d104622b11a02eee2687972c5c59d69f806f4e6a",
    domain:"f9d706ac4dbe7d7458157eaab7835f455834708f31d8307f686f16b6fe608944",
}

def tree(fn):
    return ast.parse(inspect.getsource(fn)).body[0]

def db_read(node):
    return isinstance(node,ast.Subscript) and isinstance(node.value,ast.Name) and node.value.id=="db"

def names(x):
    return {n.id for n in ast.walk(x) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}

class Fix(ast.NodeTransformer):
    """Specialize branches on the known task parameters. Keep data predicates."""
    def __init__(self,**known):
        self.values=known

    def test(self,e):
        if isinstance(e,ast.BoolOp) and isinstance(e.op,ast.Or):
            bits=[self.test(x) for x in e.values]
            if None not in bits:return any(bits)
        if isinstance(e,ast.Call) and ast.unparse(e.func)=="op.endswith":
            return self.values["op"].endswith(ast.literal_eval(e.args[0]))
        if isinstance(e,ast.Compare) and len(e.ops)==1:
            key=ast.unparse(e.left)
            if key not in self.values:return
            lhs=self.values[key]
            right=e.comparators[0]
            rhs=self.values["groups"] if ast.unparse(right)=="groups" else ast.literal_eval(right)
            if isinstance(e.ops[0],ast.Eq):return lhs==rhs
            if isinstance(e.ops[0],ast.In):return lhs in rhs
            raise ValueError(ast.unparse(e))

    def visit_IfExp(self,x):
        yes=self.test(x.test)
        if yes is None:return self.generic_visit(x)
        return self.visit(x.body if yes else x.orelse)

    def visit_If(self,x):
        yes=self.test(x.test)
        if yes is None:return self.generic_visit(x)
        return self.visit(ast.Module(body=x.body if yes else x.orelse,type_ignores=[])).body

    def specialize(self,node):
        node=self.visit(node)
        for j,x in enumerate(node.body):
            if isinstance(x,ast.Return):
                node.body=node.body[:j+1]
                break
        return node

def regular_fields(s):
    active={"day","entity" if s.op=="entity_consistency" else "segment"}
    if s.minimum>=20:
        fix=Fix(op=s.op)
        c=fix.specialize(tree(reader.contrasts))
        functions=[c]
        if "paired" in names(c):functions.append(fix.specialize(tree(reader.paired)))
        for fn in functions:
            active.update(x.attr for x in ast.walk(fn) if isinstance(x,ast.Attribute)
                          and ast.unparse(x.value)=="r")
        return active
    fix=Fix(op=s.op)
    fn=fix.specialize(tree(reader.temporal))
    if s.op=="coverage_gap_detection":
        # Only length of the value list, retained keys and monthly sample sizes enter.
        assert [ast.unparse(x) for x in ast.walk(fn) if isinstance(x,ast.Subscript)]==["series[t][0]","series[t][0]","series[t]","series[t]"]
        assert sum(isinstance(x,ast.Call) and ast.unparse(x)=="len(vs)" for x in ast.walk(fn))==1
    else:
        active.add("value")
    if "association" in names(fn) and "rates" in names(fix.specialize(tree(reader.association))):
        active.add("event")
    return active

def case_reads(i,source):
    """Slice the seven replacement requests on their actual count predicates."""
    fix=Fix(i=i,**{"source(i)":source})
    fn=fix.specialize(tree(coverage.oracle))
    include,=[n for n in fn.body if isinstance(n,ast.FunctionDef) and n.name=="include"]
    used=names(fix.specialize(include))
    out=set()
    for line in fn.body:
        if isinstance(line,ast.Assign) and ast.unparse(line.targets[0]) in used|{"units"}:
            for n in ast.walk(line.value):
                if db_read(n):out.add(ast.literal_eval(n.slice))
                if isinstance(n,ast.Call) and ast.unparse(n.func)=="db.get":
                    out.add(ast.literal_eval(n.args[0]))
    return out

@cache
def resolve(src,field,probe=None):
    """Read dependencies from the six record generators. Track their iteration too."""
    fn=tree(records.SOURCES[src])
    if probe:
        position,name=probe
        result,=[n.value for n in ast.walk(fn) if isinstance(n,ast.Yield)]
        value=result.args[position]
        # For static tests only. Do not run this modified tree.
        extra=ast.Subscript(ast.Name("db",ast.Load()),ast.Constant(name),ast.Load())
        result.args[position]=ast.IfExp(extra,ast.Constant("alternate"),value)
    groups=next((ast.literal_eval(x.value) for x in fn.body if isinstance(x,ast.Assign)
                 and ast.unparse(x.targets[0])=="groups"),{})
    fn=Fix(field=field,groups=groups).specialize(fn)
    env,output={},{}
    def expression(expr):
        deps=set()
        for v in names(expr):
            deps.update(env.get(v,set()))
        for n in ast.walk(expr):
            if not db_read(n):continue
            key=n.slice
            if isinstance(key,ast.Constant):deps.add(key.value)
            elif ast.unparse(key)=="log":
                generator,=[v for v in ast.walk(expr) if isinstance(v,ast.comprehension) and ast.unparse(v.target)=="log"]
                deps.update(ast.literal_eval(generator.iter))
            elif ast.unparse(key)=="table":deps.add(groups[field][1])
            elif ast.unparse(key)=="field + 's'":deps.add(field+"s")
            else:raise ValueError(ast.unparse(n))
        return deps
    def store(target,parents):
        for v in ast.walk(target):
            if isinstance(v,ast.Name) and isinstance(v.ctx,ast.Store):
                env[v.id]=parents
    def block(lines,control):
        for x in lines:
            if isinstance(x,ast.Assign):
                store(x.targets[0],control|expression(x.value))
            elif isinstance(x,ast.For):
                deps=control|expression(x.iter)
                store(x.target,deps)
                block(x.body,deps)
            elif isinstance(x,ast.If):
                assert not x.orelse
                if len(x.body)==1 and isinstance(x.body[0],ast.Continue):
                    control=control|expression(x.test)
                else:block(x.body,control|expression(x.test))
            elif isinstance(x,ast.Expr) and isinstance(x.value,ast.Call):
                call=x.value
                assert call.func.attr=="append"
                dest=call.func.value.value.id
                env[dest]=control|expression(call)
            elif isinstance(x,ast.Expr) and isinstance(x.value,ast.Yield):
                call=x.value.value
                assert call.func.id=="Record" and not output
                output["rows"]=control
                for col,arg in zip(records.Record._fields,call.args,strict=True):
                    output[col]=expression(arg)
            else:raise ValueError(ast.unparse(x))
    block(fn.body,set())
    return output

def probes(items,rows):
    """Inject a missing table at a live and an unused display field in the full syntax."""
    cases=0
    core={x["id"]:x for x in rows if not x["uncovered"]}
    for q in items:
        r=core[q["id"]]
        if r["rewrite"] or r["rolling"] or r["count_predicate"]:continue
        s=parse(q)
        actual=set(r["support"].split())
        fields=regular_fields(s)|{"rows"}
        live,unused=(3,1) if "entity" in fields else (1,3)
        for table in sorted(set(domain.SCHEMA[s.src])-actual):
            for j,expected in ((live,actual|{table}),(unused,actual)):
                deps=resolve(s.src,s.field,(j,table))
                assert set.union(*(deps[k] for k in fields))==expected
            cases+=1
    print("Paired live and unused expression probes",cases)
    return cases

def labels(items,contract):
    for q in items:
        uid,src=q["id"],q["source"]
        roles=domain.ROLES.get(src,())
        uses={}
        proof=""
        if uid.startswith("c"):
            uses["count_predicate"]=case_reads(uid,src)
            op="coverage_gap_detection"
        else:
            s=parse(q)
            op=s.op
            if rational.applies(s):
                uses["rolling"]={ast.literal_eval(n.slice) for n in ast.walk(tree(rational.rolling)) if db_read(n)}
            else:
                fields=regular_fields(s)|{"rows"}
                mapping=resolve(src,s.field)
                uses={t:mapping[t] for t in fields}
                if s.src=="rel-f1" and s.field=="position gain" and op=="coverage_gap_detection":
                    assert fields=={"rows","day","segment"} and uses["rows"]=={"results","qualifying"}
                    key="race_id driver_id constructor_id"
                    assert [key,"results",key] in contract["foreign_keys"]["qualifying"]
                    assert all("race_id driver_id" in contract["keys"][t] for t in ("results","qualifying"))
                    proof="count matched qualifying keys"
                    uses={t:v-{"results"}|{"qualifying"} for t,v in uses.items()}
        for u in ("",*roles):
            required=set(domain.required(s)) if u else set()
            guard=set()
            for parent in required:
                keys,=[x for x in contract["foreign_keys"][domain.FACT[src]] if x[1]==parent]
                assert keys[2] in contract["keys"][parent]
                if u==parent:guard.add(parent)
            result=set.union(guard,*uses.values())
            yield dict(id=uid,source=src,operation=op,uncovered=u,guard=" ".join(sorted(guard)),rewrite=proof,
                       support=" ".join(sorted(result)),**{t:" ".join(sorted(uses.get(t,set())))
                       for t in ("rows",*records.Record._fields,"rolling","count_predicate")})

def check(cards,path=None):
    for module,digest in PIN.items():
        assert sha256(Path(module.__file__).read_bytes()).hexdigest()==digest,module.__name__
    contract=json.loads((ROOT/"contract.json").read_text())
    items=list(map(json.loads,(ROOT/"requests.jsonl").read_text().splitlines()))
    rows=list(labels(items,contract))
    reference={(q["id"],q["uncovered"]):q for q in map(json.loads,cards.read_text().splitlines())}
    for r in rows:
        card=reference.pop((r["id"],r["uncovered"]))
        assert r["operation"]==card["parse"]["op"] and r["source"]==card["parse"]["src"]
        assert r["support"].split()==sorted(card["read"])==sorted(card["witness"]),r
    assert not reference and len(rows)==666
    assert Counter(r["id"] for r in rows if r["rewrite"])=={"q285":3,"q286":3}
    print("Static dependency check",len(rows),"declarations",sum(len(r["support"].split()) for r in rows),"memberships")
    assert probes(items,rows)==705
    # Removing the inclusion promise disables the count-only rewrite.
    contract["foreign_keys"]["qualifying"]=[]
    q,=[x for x in items if x["id"]=="q285"]
    try:
        list(labels([q],contract))
    except AssertionError:
        pass
    else:
        raise AssertionError("unjustified matching rewrite")
    if path:
        with path.open("w") as f:
            w=csv.DictWriter(f,fieldnames=rows[0],lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
    return rows
