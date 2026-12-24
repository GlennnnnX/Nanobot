"""Assemble two complementary archives from the tested offline artifacts."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from distribution.package import OUT,package

HERE=Path(__file__).parent
PARTS={"inputs":"inputs","evaluator":"evaluator","study":"study","original":"native","external":"external-rebuild","readings":"readings","reports":"reports"}

def make():
    software={"START.md":(HERE/"START.md").read_bytes(),"check_release.py":(HERE/"check_release.py").read_bytes(),
              "witnesses.html":(OUT/"TabTS-witnesses-5.0-local.html").read_bytes()}
    software["NANOBOT-LICENSE.txt"]=(HERE/"NANOBOT-LICENSE.txt").read_bytes()
    data={name:(HERE/name).read_bytes() for name in ("DATA.md","SOURCES.md")}
    for folder,src in PARTS.items():
        with ZipFile(OUT/f"TabTS-{src}-5.0-local.zip")as z:
            names=set(z.namelist())
            assert len(names)==len(z.namelist())
            manifest={p:h for h,p in (r.split("  ",1)for r in z.read("SHA256SUMS").decode().splitlines())}
            assert names==set(manifest)|{"SHA256SUMS"}
            for name in sorted(names):
                raw=z.read(name)
                if name in manifest:assert sha256(raw).hexdigest()==manifest[name]
                # Frozen test harnesses contain fixtures and code. Preserve their internal manifests.
                code=name.endswith((".py",".py.txt",".js","requirements.txt","-controller-local.zip"))
                if name.endswith(".zip")and "-controller-"not in name:
                    with ZipFile(BytesIO(raw))as inp:
                        assert not any(k.endswith((".py",".js"))for k in inp.namelist())
                dest=software if code else data
                dest[folder+"/"+name]=raw
    assert not (software.keys()&data.keys())
    for kind,items in (("software",software),("data",data)):
        package("TabTS-5.0-"+kind+"-local",items,kind.upper()+".sha256")

if __name__=="__main__":make()
