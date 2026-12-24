"""Allowlist for the colocated offline replay of retrieval experiments."""
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile
import gzip,json
from distribution.package import ROOT,OUT,package

HERE=Path(__file__).parent
FIT=ROOT/"work.nosync/triage/graded"
NAME="TabTS-study-5.0-local"

def segment(path,start,end):
    text=(ROOT/path).read_text()
    a=text.index(start)
    return text[a:text.index(end,a)]

def verified(path,*markers):
    for marker in markers:
        for line in (ROOT/marker).read_text().splitlines():
            d,k=line.split("  ",1)
            assert sha256((ROOT/k).read_bytes()).hexdigest()==d,k
    s=(ROOT/path).read_text()
    a=s.index("\n",s.index("def checked(batch):"))
    b=s.index("    data=jobs(batch)" if path.startswith("triage") else "    model=batch[:-2]",a)
    return (s[:a+1]+s[b:]).encode()

def make():
    assets={"README.md":(HERE/"STUDY.md").read_bytes(),"replay.py":(HERE/"study_check.py").read_bytes(),
            "external.py":(HERE/"study_external.py").read_bytes(),"requirements.txt":b"numpy==2.4.6\nduckdb==2.0.1\n"}
    def take(folder,names,src=ROOT,prefix="code"):
        for n in names.split():
            p=Path(folder)/n
            assets[str(Path(prefix)/p)]=(src/p).read_bytes()
    take("output","Classic400-v4.6-controller-local.zip Classic400-v4.6-selection-local.zip")
    assets["mixed.py"]=(HERE/"mixed.py").read_bytes()
    rules=(ROOT/"switch/domain.py").read_text().replace("from run import populations\n","")
    assets["vintage/domain.py"]=(rules[:rules.index("def original(")]+rules[rules.index("def match("):]).encode()
    change=(ROOT/"switch/vintages.py").read_text().replace("from domain import","from .domain import")
    change=change.replace('BASE/"work.nosync/bird/formula_1.sqlite"','BASE/"inputs/formula_1.sqlite"')
    change=change.replace('BASE.parent/"results/replay_inputs.csv"','BASE/"switch/sources.csv"')
    change=change.replace('BASE.parents[1]/"data_v2.nosync/raw"/key','BASE/"inputs"/key')
    assets["vintage/vintages.py"]=change.encode()
    for name in ("archive.md","archive.sha256"):assets["vintage/"+name]=(ROOT/"switch"/name).read_bytes()
    lines=(ROOT.parent/"results/replay_inputs.csv").read_text().splitlines()
    inputs=[s for s in lines if s.startswith("rel-f1/db/db/")]
    assert len(inputs)==5
    old="formula_1.sqlite,79770caf966707e35516fa566e24b40ae515c74ec1ec4631235245645b87b24d"
    assets["vintage/sources.csv"]=("\n".join([lines[0],*inputs,old])+"\n").encode()
    take("features","bge.npz e5.npz cross.npz",FIT)
    take("triage","design.py declarations.csv manifest.txt predict.py follow.py folds.py utility.py encode.py download.py weights.sha256.txt",FIT)
    take("triage","labels.py labels.md labels.sha256 maximizers.md catalog_features.py cross_catalog.py plans.py")
    take("triage","interval.py")
    take("triage","missing.py missing.md missing-addendum.md missing.sha256 neighbors.py")
    take("results/missing","neighbors.json.gz")
    take("results/missing","comparisons.csv bounds.csv",prefix="expected")
    take("masked","rank.md rank.sha256 rank_inputs.py rank-inputs.jsonl rank_metrics.py rank_qa.py rank_checks.py")
    take("masked","rank_run.py",prefix="audit")
    take("results/ranking","selection.csv systems.csv strict.csv",prefix="expected")
    take("masked","stability.md stability.py stability.sha256 account.py")
    take("results/ranking","stability.csv oracle.csv attribution.csv",prefix="expected")
    take("masked","strict.md strict.py strict.sha256")
    take("masked","strict_run.py",prefix="audit")
    records=sorted((ROOT/"results/strict").glob("*.json.gz"))
    assert len(records)==12
    for p in records:take("results/strict",p.name)
    take("results/nativejoins","catalog.csv final.csv")
    take("nativejoins","links.py links.md links.sha256 mention_score.py")
    take("results/mentions","mentions.csv")
    take("results/mentions","membership.csv pairs.csv rates.csv contrasts.csv",prefix="expected")
    take("results/cross_catalog","features.csv before.csv after.csv")
    take("triage","notice.md notice.sha256 notice.py graph.py graph.md graph.sha256")
    take("results/graph","proposals.csv pairs.csv summary.csv",prefix="expected")
    take("results/cross_catalog","notice.csv notice-items.csv",prefix="expected")
    take("results/cross_catalog","proposals.csv summary.csv",prefix="expected")
    take("triage","instruction.py v46.tsv protocol.md instruction.md contrasts.md utility.md contrasts.py")
    take("local4","limited.py archive.py")
    # The original file imports unrelated dialogue corpora. Keep its actual message rendering functions.
    assets["code/local4/packet.py"]=("import json\nOUT=WORK=None\ndef checked(): raise RuntimeError('Select a study first')\n"+
                                   segment("local4/packet.py","MODEL=","SYSTEM=")+segment("local4/packet.py","def dumps","def message")).encode()
    take("switch","cards.py edition.py instruction.py routing.tsv score.py reading.py models.md protocol.md semantics.md")
    take("results/graded/instruction","responses.jsonl.gz")
    take("results/universe","joint-curves.csv joint-options.csv")
    take("results/switch","certificates.jsonl canonical.json canonical.jsonl omission-rates.csv probes.csv instruction/responses.jsonl.gz mixed.csv releases.csv omissions.csv")
    take("results/universe/sensitivity","subsets.csv sets.csv tolerance.csv fixed.csv",prefix="audit")
    # The collection-time hash list covers private reviewer scripts. They are never a model input.
    # Keep the scoring logic for every reported system. The zip manifest covers the adapted replay tree.
    f=(ROOT/"switch/metric.py").read_text()
    a=f.index('    for who,answers in readers()')
    f=f[:a]+f[f.index("\ndef study(",a):]
    f=f.replace("    fixed()\n","")
    assets["code/switch/metric.py"]=f.encode()
    take("results/graded","utility/means.csv utility/delta.csv contrast/results.csv",prefix="expected")
    take("results/switch","comparisons.csv free.csv probe-summary.csv",prefix="expected")
    if (ROOT/"results/switch/position-rates.csv").exists():
        take("switch","position_score.py position.md position.tsv")
        f=(ROOT/"switch/position.py").read_text()
        assets["code/switch/position.py"]=f.replace("    verify()\n","").encode()
        take("results/switch/position","responses.jsonl.gz")
        take("results/switch","position-rates.csv position-jobs.csv",prefix="expected")
    take("output","Classic400-v5.0-controller-local.zip Classic400-v5.0-selection-local.zip TabTS-coverage-5.0-inputs-local.zip")
    take("v50","bge.npz e5.npz cross.npz",FIT.parent)
    take("results/necessity","classic2-metadata.csv")
    take("triage","reading.md partition.py partition.md unseen.py unseen.md readers.py replication.md fencing.md table50.py decompose.py scope.md scope_score.py scoped-qwen50.tsv scoped-phi50.tsv local_read.py qwen50.tsv phi50.tsv phi46.tsv")
    take("focus","build.py score.py design.md qwen.tsv phi.tsv single.md matched.py single-qwen.tsv single-phi.tsv collision.py")
    take("classic/release","access.py")
    take("focus","features.py embedded.py embeddings.md")
    take("focus","bge.npz e5.npz",FIT.parent,prefix="code/supp_features")
    take("results/focus/dense","rates.csv conditions.csv glossary.csv",prefix="expected")
    if (ROOT/"results/focus/catalog/race.csv").exists():
        take("focus","catalog.py catalog_score.py catalog.md")
        take("catalog","bge.npz e5.npz",FIT.parent,prefix="code/supp_features")
        take("results/focus/catalog","rates.csv race.csv",prefix="expected")
    take("results/focus/control","collision.csv",prefix="expected")
    assets["code/focus/single.py"]=verified("focus/single.py","focus/frozen.sha256","focus/single.sha256")
    assets["code/triage/scoped.py"]=verified("triage/scoped.py","triage/scope.sha256")
    take("triage","verify_turns.py",prefix="audit")
    assets["code/triage/repeat.py"]=verified("triage/repeat.py","triage/reading.sha256","triage/replication.sha256")
    assets["code/focus/run.py"]=verified("focus/run.py","triage/replication.sha256","focus/frozen.sha256")
    f=(ROOT/"triage/stability.py").read_text().replace("from .edition import ROOT,design","from .design import ROOT")
    f=f[:f.index("def check():")]+f[f.index("def read(f):"):]
    assets["code/triage/stability.py"]=f.replace("    setup()\n","").encode()
    assets["code/triage/manifest50.txt"]=(FIT.parent/"revision50/triage/manifest.txt").read_bytes()
    for sub,files in (("reading50","paired.csv table.csv intervals.csv plans.csv maximizers.csv references.csv concordance.csv"),("partition","means.csv"),("unseen","means.csv support.csv")):
        take("results/"+sub,files,prefix="expected")
    take("local4","collect.py README.md",prefix="audit")
    for sub,batches in (("readers",("original","qwen50","phi50","phi46")),("focus",("control","qwen50","phi50")),("single",("control","qwen50","phi50")),("scoped",("qwen50","phi50"))):
        for name in batches:
            path="results/"+sub+"/"+name
            if name not in ("original","control"):
                if not (ROOT/path/"responses.jsonl.gz").is_file():continue
                take(path,"responses.jsonl.gz")
            if sub in ("focus","single"):path=path.removesuffix("50")
            summaries=sorted(str(q.relative_to(ROOT/path))for q in (ROOT/path).rglob("*.csv")
                        if q.name in ("rates.csv","probes.csv","means.csv","combination.csv","behavior.csv","types.csv","transitions.csv","weights.csv"))
            assert summaries,path
            take(path," ".join(summaries),prefix="expected")
    take("results/exportqa","edges.csv evidence.csv protected.csv triples.csv roles.csv handle-proposals.csv "+
        "inventory.csv paired-rates.csv observed-rates.csv joins.csv join-programs.csv",prefix="audit")
    take("results/exportqa","handle-rates.csv transfer.csv direct.csv",prefix="expected")
    take("results/exportqa","direct-choices.csv direct-jobs.csv",prefix="audit")
    from exportqa.instruction import sessions
    answers={j["uid"]:r["submitted"]for j,r in sessions()if j["positions"][0][0]=="direct"}
    assert len(answers)==4652 and len(set(answers.values()))==5
    assert all(list(json.loads(v).values())==[True] and len(v)<23 for v in answers.values())
    assets["audit/direct-boolean.json.gz"]=gzip.compress(json.dumps(answers).encode(),mtime=0)
    take("exportqa","plan.md language.md three.md repetition.md handles.md crosscheck.md natural.md natural-sensitivity.md joins.md",prefix="audit")
    assets["audit/instances.json"]=(ROOT/"work.nosync/exportqa/handles/instances.json").read_bytes()
    assets["code/readers.py"]=(HERE/"study_readers.py").read_bytes()
    assets["code/reconstructions/paired.csv"]=(ROOT/"results/audit46/paired.csv").read_bytes()
    direct=ROOT/"work.nosync/readers46"
    assets["code/reconstructions/expected.jsonl"]=(direct/"expected.jsonl").read_bytes()
    for tag,folder,src in (("a","blind46","trials"),("b","blind46b","trials-b")):
        side=ROOT/"review"/folder
        for line in (side/"submissions.sha256").read_text().splitlines():
            d,k=line.split("  ")
            assert sha256((ROOT/k).read_bytes()).hexdigest()==d
        take("review/"+folder,"design.md",prefix="audit")
        for path in sorted(side.glob("*/blind.jsonl")):
            reader=path.parent.name
            for world in ("first","new","new-reverse"):
                f=path if world=="first"else direct/src/reader/world/path.name
                assets[f"code/reconstructions/{tag}/{world}/{reader}.jsonl"]=f.read_bytes()
    # Rebuild the frozen challenge from the selected edition and the unchanged labels.
    challenge="review/challenge50"
    take(challenge,"frozen.sha256 submissions.sha256 task.md design.md packet.py score.py")
    for name in ("east","north","west"):
        take(challenge+"/"+name,"common.json guide.md questions.jsonl responses.jsonl review.md")
    take("validation50","pool.sha256")
    full="review/reading68"
    if (ROOT/full/"responses.sha256").is_file():
        take(full,"inputs.sha256 responses.sha256 adjudication.md")
        for key in ("inputs","responses"):
            for line in (ROOT/full/(key+".sha256")).read_text().splitlines():
                h,p=line.split("  ",1)
                assert sha256((ROOT/full/p).read_bytes()).hexdigest()==h
                take(full,p)
        take("focus","requirements.py requirements.md requirements.sha256")
        take("results/reading68","items.csv pairs.csv means.csv fields.csv alternatives.csv",prefix="expected")
    assets["code/validation50/sample.py"]=((HERE/"study_cases.py").read_text()
        +segment("validation50/sample.py","    groups=defaultdict(list)","def generate():")).encode()
    take("results/challenge50","cases.csv",prefix="expected")
    # Only regrade stored answers. The original programs are present for static inspection.
    take("masked","plan.md timeout.md audit.py")
    take("masked","adapter.py replay.py plan.sha256",prefix="audit")
    take("selectqa","plan.jsonl")
    take("results/audit46","paired.csv")
    take("results/masked","means.csv contrasts.csv breakdown.csv batches.csv",prefix="expected")
    for name in ("blind46","blind46b"):
        for p in (ROOT/"review"/name).glob("*/solve.py"):
            assets["audit/"+str(p.relative_to(ROOT))+".txt"]=p.read_bytes()
    primary=ROOT/"work.nosync/masked/primary.sha256"
    assets["audit/masked/primary.sha256"]=primary.read_bytes()
    for marker in (ROOT/"masked/plan.sha256",primary):
        for line in marker.read_text().splitlines():
            h,p=line.split("  ",1)
            if p=="masked/replay.py":
                # The 6841 restart added a timeout branch after the primary runs.
                assert h=="f4627f9e8ba18f7e1231f66d83a93380058a452eab126109134111a735b7fd05"
                h="018e056ecdbf0d3aa3532429abf6c861ab0cdaec67b2cdd01a6f609660bbadee"
            assert sha256((ROOT/p).read_bytes()).hexdigest()==h,p
    assert sum(k.endswith(".json.gz")for k in primary.read_text().splitlines())==12
    archive=sorted((ROOT/"work.nosync/masked").glob("*.json.gz"))
    assert len(archive)==18
    for p in archive:assets["code/archive/masked/"+p.name]=p.read_bytes()
    assets["code/masked/replay.py"]=((HERE/"study_masked.py").read_text()+"\n"
         +segment("masked/replay.py","def inputs(src):","def control(")).encode()
    assets["code/masked/score.py"]=(ROOT/"masked/score.py").read_text().replace(
        "from replay import","from .replay import").encode()
    package(NAME,assets)
    with ZipFile(OUT/(NAME+".zip"))as z:
        assert len(z.namelist())==len(assets)
        assert all(sha256(z.read(n)).digest()==sha256(v).digest()for n,v in assets.items())

if __name__=="__main__":make()
