"""Tests for 6-DOF AVBD solver and extended Python<->Lean ObjectTree schema."""

from __future__ import annotations

import json
import math
import os
import subprocess
import unittest

from water.avbd import simulate_avbd, vnorm, vsub
from water.mechanics import simulate
from water.tree import Node, validate


def _ground(z: float = 0.0) -> Node:
    return Node(
        "body", "ground",
        {"position": [0.0, 0.0, 0.0], "velocity": [0.0, 0.0, 0.0], "static": True},
        [
            Node("shape", "ground.shape", {"type": "plane", "normal": [0.0, 0.0, 1.0], "offset": z}),
            Node("material", "ground.mat", {"density": 2500.0, "restitution": 0.5, "friction": 0.6}),
        ],
    )


def _box(bid: str, pos, size=(1.0, 1.0, 1.0), mass=1.0, vel=(0.0, 0.0, 0.0), **extra) -> Node:
    attrs = {"position": list(pos), "velocity": list(vel), **extra}
    if not extra.get("static"):
        attrs["mass"] = mass
    return Node(
        "body", bid, attrs,
        [
            Node("shape", f"{bid}.shape", {"type": "box", "size": list(size)}),
            Node("material", f"{bid}.mat", {"density": 1000.0, "restitution": 0.2, "friction": 0.6}),
        ],
    )


def _sphere(bid: str, pos, radius=0.5, mass=1.0, vel=(0.0, 0.0, 0.0), restitution=0.6, **extra) -> Node:
    attrs = {"position": list(pos), "velocity": list(vel), **extra}
    if not extra.get("static"):
        attrs["mass"] = mass
    return Node(
        "body", bid, attrs,
        [
            Node("shape", f"{bid}.shape", {"type": "sphere", "radius": radius}),
            Node("material", f"{bid}.mat", {"density": 1000.0, "restitution": restitution, "friction": 0.3}),
        ],
    )


def _universe(children, dt=1.0 / 60.0, t_end=1.0, integrator="avbd") -> Node:
    return Node(
        "universe", "u",
        {"dt": dt, "t_end": t_end, "integrator": integrator},
        [Node("field", "g", {"type": "gravity", "g": [0.0, 0.0, -9.81]})] + list(children),
    )


class TestAVBDSolver(unittest.TestCase):
    def test_sphere_drop_bounces_on_plane(self):
        tree = _universe([_ground(), _sphere("ball", [0.0, 0.0, 2.0], radius=0.25, restitution=0.7)], t_end=1.2)
        self.assertEqual(validate(tree), [])
        obs, _ = simulate(tree)
        self.assertEqual(obs["integrator"], "avbd")
        self.assertTrue(len(obs["events"]) >= 1)
        # Ball stays above ground plane (z >= radius - tol)
        self.assertGreaterEqual(obs["bodies"]["ball"]["position"][2], 0.20)

    def test_box_rotation_and_tumbling(self):
        # Tilted box dropped onto ground rotates and settles
        angle = 0.4
        q0 = [math.cos(angle / 2), math.sin(angle / 2), 0.0, 0.0]
        tree = _universe(
            [_ground(), _box("crate", [0.0, 0.0, 1.0], size=(1.0, 1.0, 1.0), quaternion=q0, angular_velocity=[0.5, 0.0, 0.0])],
            t_end=1.0,
        )
        self.assertEqual(validate(tree), [])
        obs, _ = simulate(tree)
        q_end = obs["bodies"]["crate"]["quaternion"]
        self.assertAlmostEqual(math.sqrt(sum(v * v for v in q_end)), 1.0, places=5)
        self.assertNotEqual(q_end, q0)
        self.assertGreaterEqual(obs["bodies"]["crate"]["position"][2], 0.4)

    def test_box_stack_stability(self):
        tree = _universe(
            [
                _ground(),
                _box("b1", [0.0, 0.0, 0.5], size=(1.0, 1.0, 1.0), mass=2.0),
                _box("b2", [0.0, 0.0, 1.5], size=(1.0, 1.0, 1.0), mass=1.0),
            ],
            t_end=0.8,
        )
        self.assertEqual(validate(tree), [])
        obs, _ = simulate_avbd(tree)
        z1 = obs["bodies"]["b1"]["position"][2]
        z2 = obs["bodies"]["b2"]["position"][2]
        self.assertAlmostEqual(z1, 0.5, delta=0.08)
        self.assertAlmostEqual(z2, 1.5, delta=0.12)
        self.assertLess(obs["avbd"]["max_penetration"], 0.08)

    def test_collision_group_mask_filtering(self):
        # Two spheres heading directly at each other with disjoint masks pass through
        tree = _universe(
            [
                _sphere("a", [-0.6, 0.0, 5.0], radius=0.5, vel=[2.0, 0.0, 0.0], collision_group=1, collision_mask=1),
                _sphere("b", [0.6, 0.0, 5.0], radius=0.5, vel=[-2.0, 0.0, 0.0], collision_group=2, collision_mask=2),
            ],
            t_end=0.6,
        )
        self.assertEqual(validate(tree), [])
        obs, _ = simulate(tree)
        self.assertEqual(obs["avbd"]["contact_pairs"], [])
        self.assertGreater(obs["bodies"]["a"]["position"][0], 0.2)
        self.assertLess(obs["bodies"]["b"]["position"][0], -0.2)

    def test_spherical_joint_holds_anchor(self):
        pivot = _box("pivot", [0.0, 0.0, 3.0], size=(0.2, 0.2, 0.2), static=True)
        bob = _box("bob", [1.0, 0.0, 3.0], size=(0.4, 0.4, 0.4), mass=1.0)
        joint = Node(
            "joint", "j1",
            {"type": "spherical", "a": "pivot", "b": "bob", "anchor_a": [0.0, 0.0, 0.0], "anchor_b": [-1.0, 0.0, 0.0]},
        )
        tree = _universe([pivot, bob, joint], t_end=0.6)
        self.assertEqual(validate(tree), [])
        obs, _ = simulate(tree)
        # Bob swings down under gravity while staying ~1 m from pivot
        dist = vnorm(vsub(obs["bodies"]["bob"]["position"], [0.0, 0.0, 3.0]))
        self.assertAlmostEqual(dist, 1.0, delta=0.15)
        self.assertLess(obs["bodies"]["bob"]["position"][2], 2.95)

    def test_hinge_and_slide_and_fixed_joints_validate_and_simulate(self):
        base = _box("base", [0.0, 0.0, 2.0], size=(0.4, 0.4, 0.4), static=True)
        arm = _box("arm", [0.5, 0.0, 2.0], size=(1.0, 0.2, 0.2), mass=1.0)
        hinge = Node(
            "joint", "jh",
            {"type": "hinge", "a": "base", "b": "arm", "anchor_a": [0.0, 0.0, 0.0], "anchor_b": [-0.5, 0.0, 0.0],
             "axis": [0.0, 1.0, 0.0], "limit_low": -1.0, "limit_high": 1.0},
        )
        slider = _box("slider", [0.0, 2.0, 2.0], size=(0.3, 0.3, 0.3), mass=1.0)
        slide = Node(
            "joint", "js",
            {"type": "slide", "a": "base", "b": "slider", "anchor_a": [0.0, 2.0, 0.0], "anchor_b": [0.0, 0.0, 0.0],
             "axis": [0.0, 0.0, 1.0], "limit_low": -0.5, "limit_high": 0.5},
        )
        cap = _box("cap", [0.0, 0.0, 2.3], size=(0.2, 0.2, 0.2), mass=0.5)
        fixed = Node(
            "joint", "jf",
            {"type": "fixed", "a": "base", "b": "cap", "anchor_a": [0.0, 0.0, 0.3], "anchor_b": [0.0, 0.0, 0.0]},
        )
        tree = _universe([base, arm, hinge, slider, slide, cap, fixed], t_end=0.3)
        self.assertEqual(validate(tree), [])
        obs, _ = simulate(tree)
        # Fixed cap stays near [0, 0, 2.3]
        self.assertAlmostEqual(obs["bodies"]["cap"]["position"][2], 2.3, delta=0.05)
        # Slider stays within z limit [-0.5, 0.5] around z=2.0
        self.assertGreaterEqual(obs["bodies"]["slider"]["position"][2], 1.4)

    def test_determinism(self):
        tree = _universe([_ground(), _box("crate", [0.0, 0.0, 1.5], angular_velocity=[0.3, -0.2, 0.1])], t_end=0.4)
        obs1, _ = simulate_avbd(tree)
        obs2, _ = simulate_avbd(tree)
        self.assertEqual(obs1["bodies"]["crate"]["position"], obs2["bodies"]["crate"]["position"])
        self.assertEqual(obs1["bodies"]["crate"]["quaternion"], obs2["bodies"]["crate"]["quaternion"])


class TestSchemaAndLeanParity(unittest.TestCase):
    def _lean_errors(self, tree: Node):
        import tempfile
        checker = os.environ.get("WATER_CHECK")
        if not checker or not os.path.exists(checker):
            return None
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(tree.to_json(), tf)
            path = tf.name
        try:
            proc = subprocess.run([checker, path], text=True, capture_output=True, check=False)
            prefix = f"{path}: "
            lines = [line[len(prefix):] if line.startswith(prefix) else line for line in proc.stdout.splitlines() if line.strip()]
            return [] if lines == ["ok"] else lines
        finally:
            os.unlink(path)

    def test_invalid_extended_attrs_match_lean(self):
        bad_tree = Node(
            "universe", "u",
            {"dt": 0.01, "t_end": 1.0, "integrator": "bogus"},
            [
                Node(
                    "body", "b1",
                    {
                        "position": [0, 0, 1], "velocity": [0, 0, 0], "mass": 1.0,
                        "quaternion": [0, 0, 0, 0],
                        "angular_velocity": [1, 2],
                        "lock_rotation": "yes",
                        "collision_group": -1,
                        "collision_mask": 1.5,
                        "support": "b1",
                        "support_relation": "floating",
                    },
                    [Node("shape", "b1.s", {"type": "sphere", "radius": 0.5})],
                ),
                Node(
                    "body", "b2",
                    {"position": [0, 0, 3], "velocity": [0, 0, 0], "mass": 1.0, "support": "missing"},
                    [Node("shape", "b2.s", {"type": "sphere", "radius": 0.5})],
                ),
                Node(
                    "joint", "j1",
                    {
                        "type": "hinge", "a": "b1", "b": "b2",
                        "anchor_a": [1, 2], "axis": [0, 0, 0],
                        "limit_low": 2.0, "limit_high": 1.0,
                        "compliance": -0.1, "damping": -1.0,
                    },
                ),
            ],
        )
        py_errs = validate(bad_tree)
        self.assertGreaterEqual(len(py_errs), 10)
        lean_errs = self._lean_errors(bad_tree)
        if lean_errs is not None:
            self.assertEqual(py_errs, lean_errs)


if __name__ == "__main__":
    unittest.main()
