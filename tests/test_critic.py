"""Tests for Code2Worlds-2 M1 SimReady Compiler and M2 7-Signal Critic."""

from __future__ import annotations

import unittest

from water.compile import compile_scene, infer_support_graph
from water.critic import critique
from water.mechanics import simulate
from water.tree import Node, validate


def _ground() -> Node:
    return Node(
        "body", "ground",
        {"position": [0.0, 0.0, 0.0], "velocity": [0.0, 0.0, 0.0], "static": True},
        [
            Node("shape", "ground.shape", {"type": "plane", "normal": [0.0, 0.0, 1.0], "offset": 0.0}),
            Node("material", "ground.mat", {"density": 2500.0, "restitution": 0.2, "friction": 0.6}),
        ],
    )


def _box(bid: str, pos, size=(1.0, 1.0, 1.0), mass=1.0, vel=(0.0, 0.0, 0.0)) -> Node:
    attrs = {"position": list(pos), "velocity": list(vel)}
    if mass is not None:
        attrs["mass"] = mass
    return Node(
        "body", bid, attrs,
        [
            Node("shape", f"{bid}.shape", {"type": "box", "size": list(size)}),
            Node("material", f"{bid}.mat", {"density": 500.0, "restitution": 0.1, "friction": 0.7}),
        ],
    )


class TestM1CompileAndM2Critic(unittest.TestCase):
    def test_m1_infers_mass_and_support_graph_and_settles(self):
        tree = Node(
            "universe", "u",
            {"dt": 1.0 / 60.0, "t_end": 1.0, "integrator": "avbd"},
            [
                Node("field", "g", {"type": "gravity", "g": [0.0, 0.0, -9.81]}),
                _ground(),
                _box("crate", [0.0, 0.0, 0.54], size=(1.0, 1.0, 1.0), mass=None),
            ],
        )
        compiled, report = compile_scene(tree, settle_time=0.4)
        self.assertEqual(validate(compiled), [])
        self.assertAlmostEqual(report["inferred_masses"]["crate"], 500.0, places=3)
        self.assertIn("crate", report["support_graph"])
        self.assertEqual(report["support_graph"]["crate"]["support"], "ground")
        self.assertEqual(report["support_graph"]["crate"]["relation"], "on_surface")
        self.assertTrue(report["settled_ok"])

    def test_m1_stacked_boxes_support_graph(self):
        tree = Node(
            "universe", "u",
            {"dt": 1.0 / 60.0, "t_end": 0.5, "integrator": "avbd"},
            [
                Node("field", "g", {"type": "gravity", "g": [0.0, 0.0, -9.81]}),
                _ground(),
                _box("bottom", [0.0, 0.0, 0.5]),
                _box("top", [0.0, 0.0, 1.5]),
            ],
        )
        graph = infer_support_graph(tree)
        self.assertEqual(graph["bottom"], {"support": "ground", "relation": "on_surface"})
        self.assertEqual(graph["top"], {"support": "bottom", "relation": "supported_by"})

    def test_m2_critic_passes_healthy_scene(self):
        tree = Node(
            "universe", "u",
            {"dt": 1.0 / 60.0, "t_end": 0.6, "integrator": "avbd"},
            [
                Node("field", "g", {"type": "gravity", "g": [0.0, 0.0, -9.81]}),
                _ground(),
                _box("crate", [0.0, 0.0, 1.2], vel=[1.5, 0.0, 0.0]),
            ],
        )
        obs, _ = simulate(tree)
        verdict = critique(tree, obs, expect_motion=True)
        self.assertTrue(verdict["ok"], verdict)
        self.assertEqual(verdict["score"], 1.0)
        self.assertEqual(len(verdict["signals"]), 7)
        self.assertGreater(verdict["signals"]["interaction_displacement"]["max_displacement"], 0.1)

    def test_m2_critic_flags_stagnant_scene(self):
        tree = Node(
            "universe", "u",
            {"dt": 1.0 / 60.0, "t_end": 0.2, "integrator": "avbd"},
            [
                _ground(),
                _box("crate", [0.0, 0.0, 0.5]),
            ],
        )
        obs, _ = simulate(tree)
        verdict = critique(tree, obs, expect_motion=True)
        self.assertFalse(verdict["ok"])
        codes = [f["code"] for f in verdict["failures"]]
        self.assertIn("no_motion", codes)


if __name__ == "__main__":
    unittest.main()
