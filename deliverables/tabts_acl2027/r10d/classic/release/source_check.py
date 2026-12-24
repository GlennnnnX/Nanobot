"""Verify the external screen using local source archives. Nothing is downloaded."""
from hashlib import sha256
from pathlib import Path
import os,sys

def fingerprint(path):
    with path.open("rb")as h:
        first=next(h)
        return sha256(first+b"".join(sorted(h))).hexdigest()

def main():
    assert __debug__ and sys.version_info[:2]==(3,11)
    if len(sys.argv)!=2:raise SystemExit("python -uB validate.py /path/to/inputs")
    os.environ["TABTS_SOURCES"]=str(Path(sys.argv[1]).resolve(strict=True))
    from source_bridge import checked,prepare,OUT,WORK,BASE
    from external import evidence,labels,conditional,packets,distinct,joins
    from upstream import dumps,save
    checked()
    if not (WORK/"digests.json").is_file():
        if WORK.exists():raise SystemExit("Incomplete input inventory. Use a fresh extraction.")
        prepare()
    evidence.main()
    labels.main()
    conditional.evaluate()
    conditional.summary()
    joins.main()
    for line in (BASE/"expected.sha256").read_text().splitlines():
        h,k=line.split("  ")
        assert fingerprint(OUT/k)==h,k
        print(k,"verified without row-order dependence")
    group=distinct.unique(packets.cases())
    assert len(group)==1163
    jobs=packets.jobs()
    assert len(jobs)==5181
    digest=sha256("".join(dumps(j)+"\n"for j in jobs).encode()).hexdigest()
    assert digest=="3a32f03d572e204a13c9a444f0824f9871625922b3f33a7bd6d9b796d89b5cd4"
    save(OUT/"unique-cases.csv",group)
    print("Verified 1,163 cases, 5,181 distinct messages and their private routes.")

if __name__=="__main__":main()
