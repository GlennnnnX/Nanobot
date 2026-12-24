"""Post hoc. Relate each answer flip to coverage, selected bytes and CSV cells."""
from collections import Counter,defaultdict
from statistics import fmean
from pathlib import Path
import csv,json

BASE=Path(__file__).resolve().parents[1]
OUT=BASE/"results/masked"

def main():
    with (OUT/"per-request.csv").open()as h:
        by={(r["reader"],r["mode"],r["arm"],r["id"]):r for r in csv.DictReader(h)}
    pairs=defaultdict(dict)
    for x in map(json.loads,(BASE/"selectqa/plan.jsonl").read_text().splitlines()):
        for j in x["arms"]:pairs[x["id"]][j]=tuple(x["tables"])
    assert len(pairs)==400
    results=[]
    for reader in "ab":
        for mode in ("fill","empty"):
            for source in sorted({r["source"]for r in by.values()}):
                counts=Counter()
                diffs=defaultdict(list)
                for i,s in pairs.items():
                    a,b=(by[reader,mode,arm+"-3",i]for arm in ("kept","declared"))
                    if a["source"]!=source:continue
                    gain=int(a["success"])-int(b["success"])
                    cover=int(float(a["cover"])-float(b["cover"]))
                    for k in ("rows","cells","bytes"):
                        delta=float(a[k])-float(b[k])
                        diffs[k].append(delta)
                        if gain==1:counts["won_cheaper_"+k]+=int(delta<0)
                    counts["selected"]+=int(s[3]!=s[2])
                    counts["won"]+=int(gain>0)
                    counts["lost"]+=int(gain<0)
                    counts["same"]+=int(gain==0)
                    counts["covered"]+=int(cover>0)
                    counts["uncovered"]+=int(cover<0)
                    counts["unexplained"]+=int(bool(gain and gain!=cover))
                    counts["flip_with_failure"]+=int(bool(gain and float(a["fail"])+float(b["fail"])))
                    assert float(a["tables"])==float(b["tables"])==3
                    if s[2]==s[3]:assert gain==cover==0
                results.append(dict(reader=reader,mode=mode,source=source,n=len(diffs["bytes"]),
                    **{k:counts[k]for k in ("selected","won","lost","same","covered","uncovered","unexplained",
                        "flip_with_failure","won_cheaper_bytes","won_cheaper_rows","won_cheaper_cells")},
                    **{"delta_"+k:fmean(v)for k,v in diffs.items()}))
    with (OUT/"breakdown.csv").open("w")as h:
        w=csv.DictWriter(h,results[0].keys(),lineterminator="\n")
        w.writeheader()
        w.writerows(results)
    for x in results:
        if x["selected"]:print(*x.values())

if __name__=="__main__":main()
