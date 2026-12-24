"""A restricted bag interpreter for equijoins with projection, grouping and counts."""
from collections import Counter
from dataclasses import dataclass
import operator

from sqlglot import exp,parse_one
from sqlglot.errors import SqlglotError
from relcheck.reduce import conjunctions
from alignmenttest.keys import fields,relations
from transfer.copies import ident

class Unsupported(ValueError):pass

def require(test,reason):
    if not test:raise Unsupported(reason)

OPS={exp.EQ:operator.eq,exp.NEQ:operator.ne,exp.LT:operator.lt,exp.LTE:operator.le,exp.GT:operator.gt,exp.GTE:operator.ge}

@dataclass
class Query:
    fact:str
    dimensions:dict
    projection:list
    groups:list
    distinct:bool
    having:tuple

    def label(self,u=""):
        columns={*self.groups,*self.projection}-{None}
        required={t for t,col in columns if t!=self.fact and col!=self.dimensions[t][0]}
        return required|{self.fact}|({u}if u else set())

    def execute(self,data):
        parents={}
        for p,(k,f)in self.dimensions.items():
            if p not in data:continue
            parents[p]={}
            for row in data[p]:
                v=row[k]
                if v is None:continue
                require(v not in parents[p],"nonunique")
                parents[p][v]=row
        counts=Counter()
        labels={}
        result=Counter()
        grouped=bool(self.groups or None in self.projection)
        for fact in data[self.fact]:
            if any(fact[f] is None or p in parents and fact[f]not in parents[p]
                   for p,(k,f)in self.dimensions.items()):continue
            def get(pair):
                if pair is None:return None
                t,k=pair
                if t==self.fact:return fact[k]
                pk,f=self.dimensions[t]
                if t not in data:
                    assert pk==k
                    return fact[f]
                v=parents[t][fact[f]]
                require(type(v[pk])is type(fact[f]),"key-type")
                return v[k]
            output=tuple(map(get,self.projection))
            if not grouped:
                result[output]+=1
                continue
            g=tuple(map(get,self.groups))
            require(labels.setdefault(g,output)==output,"ungrouped-display")
            counts[g]+=1
        if grouped and not self.groups and not counts:
            counts[()]=0
            labels[()]=tuple(None for _ in self.projection)
        for g,n in counts.items():
            if self.having and not self.having[0](n,self.having[1]):continue
            r=tuple(n if col is None else value for col,value in zip(self.projection,labels[g]))
            result[r]+=1
        return Counter(result.keys())if self.distinct else result

def compiler(db,names):
    declared,unique=relations(db,names)
    schema=fields(db,names)
    plain={t for t,v in names.items()if "COLLATE"not in db.execute(
            "SELECT sql FROM sqlite_schema WHERE name=? AND type='table'",(v,)).fetchone()[0].upper()}

    def parse(sql):
        try:q=parse_one(sql,read="sqlite")
        except SqlglotError:raise Unsupported("parse")
        require(isinstance(q,exp.Select)and len(list(q.find_all(exp.Select)))==1,"nested")
        require(q.args.get("from_")and q.args.get("joins"),"no-join")
        require(all(k in ("expressions","from_","joins","distinct","group","having","order")or not v
                    for k,v in q.args.items()),"clause")
        refs=[q.args["from_"].this,*[j.this for j in q.args["joins"]]]
        require(all(isinstance(t,exp.Table)and not t.db and not t.catalog and not t.args.get("pivots")for t in refs),"table")
        aliases={t.alias_or_name.lower():t.name.lower()for t in refs}
        tables=set(aliases.values())
        require(len(tables)==len(aliases)==len(refs)and tables<=plain,"table-or-collation")
        def column(e):
            require(isinstance(e,exp.Column),"expression")
            k=e.name.lower()
            hit=[t for a,t in aliases.items()if k in schema[t] and (not e.table or e.table.lower()==a)]
            require(len(hit)==1,"column")
            return (hit[0],k)
        def count(e):
            return isinstance(e,exp.Count)and isinstance(e.this,exp.Star)and not e.expressions
        links=[]
        for j in q.args["joins"]:
            require(not j.side and j.kind in ("","INNER")and not j.args.get("using")and not j.args.get("method"),"join")
            for term in conjunctions(j.args.get("on")):
                require(isinstance(term,exp.EQ),"predicate")
                a,b=column(term.this),column(term.expression)
                matches=[(p,c)for p,c in ((a,b),(b,a))if (p,c)in declared and p in unique and p[0]!=c[0]]
                require(len(matches)==1,"foreign-key")
                links.extend(matches)
        facts={c[0]for p,c in links}
        dims={p[0]:(p[1],c[1])for p,c in links}
        require(len(facts)==1 and len(dims)==len(links)==len(tables)-1 and not facts&dims.keys(),"not-star")
        fact,=facts
        proj=[]
        for x in q.expressions:
            e=x.this if isinstance(x,exp.Alias)else x
            proj.append(None if count(e)else column(e))
        group=q.args.get("group")
        groups=list(map(column,group.expressions))if group else []
        require(groups or None not in proj or all(p is None for p in proj),"bare")
        test=()
        if q.args.get("having"):
            e=q.args["having"].this
            require(type(e) in OPS and groups and count(e.this)and isinstance(e.expression,exp.Literal)
                    and e.expression.is_int,"having")
            test=(OPS[type(e)],int(e.expression.this))
        return Query(fact,dims,proj,groups,bool(q.args.get("distinct")),test)
    return parse

def records(db,name):
    f=db.execute("SELECT * FROM "+ident(name))
    keys=[c[0].lower()for c in f.description]
    result=[]
    for x in f:
        require(not any(isinstance(v,bytes)for v in x),"binary")
        result.append(dict(zip(keys,x,strict=True)))
    return result
