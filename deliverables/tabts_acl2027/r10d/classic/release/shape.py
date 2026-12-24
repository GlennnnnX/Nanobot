"""Answer shape on the controller. Values of reference answers are never needed."""
from functools import cache
import json
from .score import ROOT

@cache
def schemas():
    return json.loads((ROOT/"row-schema.json").read_text())

def validate(uid,rows):
    fields,keys=schemas()[uid]
    seen=set()
    for r in rows:
        if type(r)is not dict or r.keys()!=fields.keys():
            raise ValueError("expected exactly the requested fields")
        for k,v in r.items():
            if fields[k]=="text":
                if type(v)is not str:raise ValueError("expected text")
            elif type(v)not in (float,int)or not abs(v)<=1e50:
                raise ValueError("expected a finite number in range")
        key=tuple(r[k]for k in keys)
        if key in seen:raise ValueError("duplicate row key")
        seen.add(key)
