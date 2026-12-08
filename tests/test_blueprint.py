import json
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from water import imagine
from water.read import read
from water.tree import tree_id
from water.verse import to_verse

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = sorted(p for p in (ROOT / "examples").iterdir() if p.is_dir() and not (p / "steer.txt").exists())
BOOK = os.environ.get("VERSE_BOOK")


def water(*args):
    return subprocess.run([sys.executable, "-m", "water", *args], capture_output=True, text=True, cwd=ROOT)


class BlueprintTest(unittest.TestCase):
    def test_universe_xml(self):
        xml, tree, obs, unread = imagine("A 2 kg steel ball is dropped from 10 m onto a wooden floor.")
        u = ET.fromstring(xml)
        self.assertEqual(u.tag, "universe")
        self.assertEqual(u.get("id"), tree_id(tree))
        self.assertEqual([c.tag for c in u], ["read", "tree", "mechanics", "observe", "unread"])
        self.assertEqual(u.find("mechanics").get("integrator"), "velocity-verlet")
        self.assertEqual(u.find("tree/body[@id='ball']").get("read.mass"), "2 kg")
        self.assertTrue(u.findall("observe/contact"))

    def test_unread_in_xml(self):
        xml, *_ = imagine("A ball is dropped by a quokka.")
        self.assertIn("quokka", ET.fromstring(xml).find("unread").text)

    def test_examples_are_current(self):
        """examples/*/ is exactly what `water imagine --out` writes today."""
        for d in EXAMPLES:
            with tempfile.TemporaryDirectory() as t:
                r = water("imagine", (d / "prompt.txt").read_text().strip(), "--out", t)
                self.assertEqual(r.returncode, 0, r.stderr)
                for f in ("tree.json", "universe.xml", "universe.verse"):
                    self.assertEqual((Path(t) / f).read_text(), (d / f).read_text(), f"{d.name}/{f}")

    def test_cli(self):
        r = water("imagine", "A ball falls from 2 m.")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("<universe "))
        with tempfile.TemporaryDirectory() as t:
            csv = Path(t) / "trace.csv"
            self.assertEqual(water("imagine", "A ball falls from 2 m.", "--trace", str(csv)).returncode, 0)
            self.assertEqual(csv.read_text().splitlines()[0], "t,body,x,y,z,vx,vy,vz")
            bad = Path(t) / "bad.json"
            j = json.loads((ROOT / "examples/drop/tree.json").read_text())
            j["attrs"]["dt"] = -1
            bad.write_text(json.dumps(j))
            r = water("check", str(ROOT / "examples/drop/tree.json"), str(bad))
            self.assertEqual(r.returncode, 1)
            self.assertIn("dt must be > 0", r.stdout)


class VerseTest(unittest.TestCase):
    def test_declarations(self):
        tree, _ = read("A simple pendulum of length 2 m with a 1 kg bob is released from 10 degrees.")
        v = to_verse(tree)
        for decl in ("vec3 := struct<computes>:", "universe := struct:", "Blueprint<public>:universe ="):
            self.assertIn(decl, v)
        self.assertIn(f'Id := "{tree_id(tree)}"', v)
        self.assertIn("Type := joint_type.Rod", v)
        self.assertEqual(v.count("{"), v.count("}"))
        self.assertEqual(v.count("("), v.count(")"))

    @unittest.skipUnless(BOOK, "set VERSE_BOOK to a checkout of github.com/verselang/book")
    def test_lexes(self):
        files = [str(d / "universe.verse") for d in (ROOT / "examples").iterdir() if d.is_dir()]
        r = subprocess.run([sys.executable, str(ROOT / "tools/verse_lex.py"), BOOK, *files], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
