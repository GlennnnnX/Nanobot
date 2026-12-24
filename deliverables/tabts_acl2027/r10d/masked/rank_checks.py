"""Independent small cases for joint score bounds and batch grading."""
from fractions import Fraction
from itertools import combinations, product
from math import lcm

from .rank_qa import record
from triage.missing import differences, separate

def check():
    world = ("a","b","c")
    ranks = [["abc","bca","cab","bac"], ["cab","bca","acb","abc"]]
    for b in (1,2,3,4):
        for fixed in ("","a","ab","abc"):
            scale = lcm(*range(1,7))*2
            gaps,_ = differences(set(world),frozenset(fixed),ranks,b,scale)
            assert len(gaps) == 2**(3-len(fixed))
            for keep in product((True,False),repeat=3):
                k = frozenset(t for t,v in zip(world,keep) if v)
                if not set(fixed) <= k: continue
                for j, fn in enumerate((lambda p: Fraction(2*len(p&k),len(p)+len(k)),
                                        lambda p: int(k <= p))):
                    v = [sum(fn(set(t[:b])) for t in model)*Fraction(1,2) for model in zip(*ranks)]
                    assert list(gaps[k][j]) == [scale*(x-y) for x,y in combinations(v,2)]
    def value(delta): return [{"name":"A","n":delta}]
    assert not separate(value(0.),value(.0001),["name"])
    assert separate(value(0.),value(.0001001),["name"])
    assert separate(value(0.),[],["name"])
    gold = dict(answer=[],keys=["name"])
    for code,outcome,key in ((0,{"q001":[]},"correct"),(1,{"q001":[]},"fail"),(124,{},"fail"),
                             (0,{},"missing"),(0,{"q001":None},"abstain"),(0,{"q001":False},"invalid"),
                             (0,{"q001":[{"name":"missing fields"}]},"invalid")):
        r = record(dict(code=code,answers=outcome,bytes=0),"q001",gold)
        assert r[key] and r["correct"] == int(key=="correct")
    print("Partial-label scores and failure handling passed")

if __name__ == "__main__": check()
