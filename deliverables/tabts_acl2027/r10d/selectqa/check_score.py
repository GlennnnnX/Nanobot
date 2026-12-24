"""Exercise the answer and coverage code without running a model."""
from itertools import combinations, product
from statistics import fmean
from math import isclose
from copy import deepcopy
from score import gold_edges,checksets,record

def rejects(f,*args):
    try:f(*args)
    except AssertionError:return
    raise AssertionError("accepted malformed input")

def test_checks():
    worlds=tuple(range(8))
    edges=gold_edges([[{"v":i%4}]for i in worlds])
    assert edges==[3]*8
    assert gold_edges([[{"v":x}]for x in (1.,1.0001,1.00011,1.00011)])==[2,0,2,0]
    for flags in product((0,1),repeat=8):
        if sum(flags)in (0,8):continue
        m=checksets(flags,edges)
        assert m["axes"]==2 and m["all_evidence"]==1
        def run(groups,mode):
            subsets=[{flags[i]for i in g}for g in groups]
            return fmean(0 in x if mode=="fail"else len(x)==2 for x in subsets)
        for size,prefix in ((4,"star"),(5,"opposite")):
            # Enumerate all vertices within Hamming distance one, then add the farthest.
            centers=[[j for j in worlds if (j^i).bit_count()<=1 or size==5 and (j^i).bit_count()==3]for i in worlds]
            for metric in ("fail","mixed"):
                assert isclose(m[prefix+"_"+metric],run(centers,metric))
                p=run(combinations(worlds,size),metric)
                assert isclose(m["uniform_"+metric+str(size-3)],p,abs_tol=1e-12)
    for flag,ed in (([1,0]*4,[]),([1,0]*4,[8]*8),([1,-1]*4,[0]*8),([1,0]*4,[1]+[0]*7),([1,0]*3,[0]*6)):
        rejects(checksets,flag,ed)

def test_record():
    ref={"keys":["k"],"answer":[]}
    targets=[[{"k":"a","x":j}] for j in range(8)]
    good=[v for x in [ref["answer"]]+targets for v in (x,x)]
    r=dict(status="allowed",values=good,outcomes=["pass"]*len(good))
    v,b=record(r,ref,targets)
    assert all(b)and v["complete"]==v["practice"]==1 and not v["mixed"]
    f=deepcopy(r)
    f["values"][0]=None
    f["outcomes"][0]="columns"
    v,b=record(f,ref,targets)
    assert all(b)and not v["practice"]and v["order_flip"]
    f["values"][5]=[{"k":"b","x":1}]
    rejects(record,f,ref,targets)
    f["outcomes"][5]="wrong"
    v,b=record(f,ref,targets)
    assert v["mixed"] and v["mean"]==.875 and b==[True,False]+[True]*6
    f["outcomes"].pop()
    rejects(record,f,ref,targets)
    for state in ("truncated","abstain","parse"):
        v,b=record(dict(status=state,values=[],outcomes=[]),ref,targets)
        assert not any(b) and not v["any"]and not v["grammar"]
    rejects(record,dict(r,status="truncated"),ref,targets)

if __name__=="__main__":
    assert __debug__
    test_checks()
    test_record()
    print("PASS · 254 nonconstant Boolean cubes and synthetic paired outputs")
