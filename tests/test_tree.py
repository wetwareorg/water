import copy
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from water.tree import Node, canonical, tree_id, validate

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = sorted((ROOT / "examples").glob("*/tree.json"))
CHECK = os.environ.get("WATER_CHECK") or str(ROOT / "lean/.lake/build/bin/water-check")


def load(name):
    return json.loads((ROOT / "examples" / name / "tree.json").read_text())


def find(j, nid):
    if j["id"] == nid:
        return j
    for c in j.get("children", []):
        if (r := find(c, nid)) is not None:
            return r


def mutate(name, nid, f):
    j = copy.deepcopy(load(name))
    f(find(j, nid))
    return j


def drop(key):
    return lambda n: n["attrs"].pop(key)


def put(key, value):
    return lambda n: n["attrs"].__setitem__(key, value)


BROKEN = {
    "root": ("drop", "universe", lambda n: n.__setitem__("kind", "x")),
    "dt": ("drop", "universe", put("dt", 0)),
    "dup": ("drop", "ball.shape", lambda n: n.__setitem__("id", "ball")),
    "nesting": ("drop", "ball", lambda n: n["children"].append({"kind": "universe", "id": "u2", "attrs": {"dt": 1, "t_end": 1}})),
    "no_shape": ("drop", "ball", lambda n: n["children"].pop(0)),
    "mass": ("drop", "ball", put("mass", -1)),
    "static_mass": ("drop", "ground", put("mass", 1)),
    "position": ("drop", "ball", put("position", [0, 0])),
    "dynamic_plane": ("drop", "ground", put("static", False)),
    "shape_type": ("drop", "ball.shape", put("type", "torus")),
    "radius": ("drop", "ball.shape", drop("radius")),
    "box": ("ramp", "block.shape", put("size", [1, 0, 1])),
    "normal": ("drop", "ground.shape", put("normal", [0, 0, 0])),
    "restitution": ("drop", "ball.material", put("restitution", 1.5)),
    "friction": ("drop", "ball.material", put("friction", -0.1)),
    "gravity": ("drop", "gravity", put("g", "down")),
    "fluid": ("float", "fluid", put("density", 0)),
    "surface": ("float", "fluid", put("surface", "top")),
    "joint_end": ("spring", "spring", put("b", "nobody")),
    "joint_same": ("spring", "spring", put("a", "block")),
    "joint_static": ("spring", "spring", put("b", "ground")),
    "stiffness": ("spring", "spring", put("stiffness", 0)),
    "rod": ("pendulum", "rod", put("length", -2)),
}


def broken():
    return {k: mutate(name, nid, f) for k, (name, nid, f) in BROKEN.items()}


class TreeTest(unittest.TestCase):
    def test_examples_are_valid(self):
        self.assertTrue(EXAMPLES)
        for p in EXAMPLES:
            self.assertEqual(validate(Node.from_json(json.loads(p.read_text()))), [], p)

    def test_each_rule_fires(self):
        for k, j in broken().items():
            self.assertTrue(validate(Node.from_json(j)), k)

    def test_round_trip_and_id(self):
        for p in EXAMPLES:
            j = json.loads(p.read_text())
            t = Node.from_json(j)
            self.assertEqual(t.to_json(), j)
            self.assertEqual(canonical(Node.from_json(t.to_json())), canonical(t))
            self.assertRegex(tree_id(t), r"^sha256:[0-9a-f]{64}$")

    def test_id_ignores_provenance(self):
        j = load("drop")
        t, u = Node.from_json(j), Node.from_json(j)
        u.read, u.assumed = {}, []
        self.assertEqual(tree_id(t), tree_id(u))

    @unittest.skipUnless(Path(CHECK).exists(), "lean checker not built (cd lean && lake build)")
    def test_lean_agrees(self):
        """The Lean checker reports exactly the Python errors, tree by tree."""
        with tempfile.TemporaryDirectory() as d:
            cases = {p.parent.name: json.loads(p.read_text()) for p in EXAMPLES} | {"broken_" + k: j for k, j in broken().items()}
            files = []
            for k, j in cases.items():
                f = Path(d) / f"{k}.json"
                f.write_text(json.dumps(j))
                files.append(f)
            out = subprocess.run([CHECK, *map(str, files)], capture_output=True, text=True).stdout.splitlines()
            for f in files:
                lean = [line.split(": ", 1)[1] for line in out if line.startswith(f"{f}: ")]
                errs = validate(Node.from_json(json.loads(f.read_text())))
                self.assertEqual(lean, errs or ["ok"], f.stem)


if __name__ == "__main__":
    unittest.main()
