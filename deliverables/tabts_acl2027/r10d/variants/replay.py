"""Offline by default. Optionally repeat the source checks in a temporary directory."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent

def read(name):
    with (HERE / "results/variants" / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))

def audit():
    inventory = read("inventory")
    assert len(inventory) == len({r["id"] for r in inventory}) == 618
    flags = "group", "source", "db", "question_set", "program_set"
    by_id = {r["id"]: r for r in inventory}
    supports = {}
    for r in read("supports"):
        name = r["id"]
        assert by_id[name]["source"] == r["source"]
        s = supports.setdefault(name, {})
        assert r["reading"] not in s
        s[r["reading"]] = frozenset(r["tables"].split("|"))
    for name, item in by_id.items():
        sets = supports[name].values()
        assert len(sets) == int(item["distinct"])
        assert len(set(sets)) == int(item["supports"])
        u, m = len(frozenset().union(*sets)), max(map(len, sets))
        assert (u, m) == (int(item["union"]), int(item["largest"]))
        assert (len(set(sets)) > 1, u > m) == (int(item["varies"]), int(item["larger"]))
        assert all(item[k] for k in flags)
    worlds = {}
    for r in read("deletions"):
        name = r["id"]
        assert r["group"] == by_id[name]["group"] and r["db"] == by_id[name]["db"]
        if r["separated"] == "1":
            assert r["changed"] == "1" and r["table"] in supports[name][r["reading"]]
        if r["status"] != "ok":
            assert r["separated"] == r["changed"] == ""
        if r["arm"] in {"even", "odd"}:
            assert 0 < int(r["deleted"]) < int(r["total"])
        key = name, r["arm"], r["table"]
        rows = worlds.setdefault(key, {})
        assert r["reading"] not in rows
        rows[r["reading"]] = r["status"]
    for (name, _, _), rows in worlds.items():
        assert rows.keys() == supports[name].keys() and len(set(rows.values())) == 1
    checks = {}
    for v in read("complete"):
        name = v["id"]
        assert v["group"] == by_id[name]["group"] and v["db"] == by_id[name]["db"]
        if v["separated"] == "1":
            assert v["changed"] == "1" and v["table"] in supports[name][v["reading"]]
        key = name, v["table"], v["arm"]
        cells = checks.setdefault(key, {})
        assert v["reading"] not in cells
        cells[v["reading"]] = v["status"], v["bags"], v["rounded"]
    assert len({k[0] for k in checks}) == 248
    for (name,t,arm), cells in checks.items():
        assert cells.keys() == supports[name].keys() and len(set(cells.values())) == 1
    extra = read("extra")
    assert len(extra) == 40 and all(v["status"] == "ok" for v in extra)
    for n in (1, 10, "original"):
        a = [v for v in extra if v["added"] == (v[n] if n == "original" else str(n))]
        assert len(a) == 10 and all((r["reading"] == "B") == (r["changed"] == "1") for r in a)
        print("Extra parents", n, "separated", sum(int(v["separated"]) for v in a),
              "clean and separated", sum(int(v["base_clean"]) * int(v["separated"]) for v in a))
    print("Checked", len(by_id), "inputs,", len(worlds), "panels including base observations")

def main():
    assert __debug__ and sys.version_info[:2] == (3, 11)
    p = argparse.ArgumentParser()
    p.add_argument("--inputs", type=Path)
    args = p.parse_args()
    for line in (HERE / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        assert sha256((HERE / name).read_bytes()).hexdigest() == digest
    audit()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copytree(HERE / "variants", root / "variants")
        source = HERE / "results/variants"
        dest = root / "results/variants"
        def run(name):
            subprocess.run([sys.executable, "-uB", "-m", "variants." + name], check=True, cwd=root)
        if args.inputs:
            local = root / "work.nosync/variants"
            local.parent.mkdir()
            local.symlink_to(args.inputs.resolve(strict=True), target_is_directory=True)
            for key in ("check", "census", "panel", "parent", "complete"):
                run(key)
        else:
            shutil.copytree(source, dest)
        run("bounds")
        run("classify")
        for f in sorted(source.glob("*.csv")):
            assert f.read_bytes() == (dest / f.name).read_bytes(), f.name
        print("Source replay passed" if args.inputs else "Offline bounds reproduced")

if __name__ == "__main__":
    main()
