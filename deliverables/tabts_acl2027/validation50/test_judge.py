"""Ephemeral fabricated inputs for control flow only. No reader data."""
from pathlib import Path
from tempfile import TemporaryDirectory
from collections import Counter
import json,unittest
from .judge import read,analyse,kappa,measures,files

def fixture(form):
    body,items=form
    rows=[dict(key=r["key"],tables=m["answer"],clarity="clear",plausibility="yes",note="")
          for r,m in zip(body["questions"],items,strict=True)]
    return dict(version=body["version"],reader=body["reader"],responses=rows)

def wire(x):
    return json.dumps(x).encode()

class Cases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a,cls.b=list(files())

    def test_reject(self):
        for x in (dict(tables=["fake"]),dict(tables="pending"),dict(note="😺"*401),
                  dict(note=None),dict(clarity=""),dict(plausibility="typo"),dict(extra="")):
            d=fixture(self.a)
            d["responses"][0].update(x)
            with self.assertRaises(ValueError):read(wire(d),*self.a)
        d=fixture(self.a)
        d["responses"][0]["tables"]*=2
        with self.assertRaises(ValueError):read(wire(d),*self.a)
        d=fixture(self.a)
        d["responses"][0]=d["responses"][1]
        with self.assertRaises(ValueError):read(wire(d),*self.a)
        with self.assertRaises(ValueError):read(wire(fixture(self.b)),*self.a)
        with self.assertRaises(ValueError):read(b'{"x":0,"x":1}',*self.a)

    def test_two_readers(self):
        a,b=fixture(self.a),fixture(self.b)
        first=next(x for x in self.a[1]if x["panel"]=="policy")
        def change(data,form,tables):
            data["responses"][form[1].index(first)].update(tables=tables,note="TEST")
        change(a,self.a,None)
        change(b,self.b,None)
        a["responses"].reverse()
        with TemporaryDirectory()as t:
            folder=Path(t)/"analysis"
            raw={"A":wire(a),"B":wire(b)}
            analyse(raw,folder)
            out=json.loads((folder/"results.json").read_bytes())
            self.assertEqual((folder/"B.json").read_bytes(),raw["B"])
            self.assertEqual(out["core"]["primary"]["both_exact"],1)
            self.assertIsNone(out["core"]["primary"]["clarity_kappa"])
            self.assertAlmostEqual(out["core"]["iid_reference_only"]["both_exact"][0],.025**(1/36))
            self.assertEqual(out["core"]["primary_interval"]["agree"]["percentile95"],[1,1])
            self.assertEqual(out["policy"]["counts"]["agree"],23)
            self.assertEqual(out["policy"]["primary"]["conditional_agreement"],1)
            self.assertEqual(out["pending"],1)
            self.assertNotIn("id",json.loads((folder/"first-pass.json").read_bytes())[0])
            with self.assertRaises(FileExistsError):analyse(raw,folder)

    def test_logic(self):
        x=dict(clarity="multiple",plausibility="no",tables=[])
        y=dict(x,tables=None)
        self.assertEqual(measures({"answer":["X"]},x,x)["agree"],1)
        self.assertEqual(measures({"answer":["X"]},y,y)["agree"],0)
        self.assertEqual(measures({"answer":["X"]},x,y)["both_selected"],0)
        self.assertAlmostEqual(kappa(Counter({("clear","multiple"):1,("multiple","clear"):1})),-1)
        self.assertAlmostEqual(kappa(Counter({("clear","clear"):3,("multiple","multiple"):2,("clear","multiple"):1})),2/3)

if __name__=="__main__":unittest.main()
