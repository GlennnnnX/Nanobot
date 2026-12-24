"""Independent evaluator tests of the coordinate shortcut and of rewritten layouts."""
from states.archive import read
from .score import measures
from .source import OUT,VIEWS,forms,target


def run():
    for split,n in (("train",4361),("dev",630),("test",1193)):
        ids=set()
        for k in read(OUT/(split+"-keys.jsonl.gz")):
            assert k["table"]not in ids and k["split"]==split
            ids.add(k["table"])
            t=forms(k["ranks"],k)
            ref={(v,q):dict(cells=[target(k,v,q)],full=1,visible=1)for v in VIEWS for q in (0,1)}
            key=measures(t,k,ref)
            assert all(key[m]==1 for m in ("joint","joint_cells","value_pattern","move_pattern","changed_same","stable_same"))
            freeze=measures(t,k,{(v,q):ref["source",q]for v,q in ref})
            assert freeze["value"]==1 and not freeze["move"]and not freeze["joint"]
            for j in (0,1):
                r=k["positions"][j]
                d=k["positions"][2]
                assert all(t["source"][i]==t["move"+str(j)][i]for i in range(len(t["source"]))if i not in (r,d))
                assert all(t["source"][i][k["column"]]==t["move"+str(j)][i][k["column"]]for i in (r,d))
        assert len(ids)==n
        print(split,n,"SQL targets and frozen-coordinate controls")


if __name__=="__main__":
    run()
