import math
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from water.flow import flow, observe, rewrite
from water.read import read
from water.steer import steer
from water.tree import tree_id, validate

ROOT = Path(__file__).resolve().parent.parent
FLOWS = sorted(p for p in (ROOT / "examples").iterdir() if (p / "steer.txt").exists())
THROW = "A ball is thrown at 20 m/s at 60 degrees."


def water(*args):
    return subprocess.run([sys.executable, "-m", "water", *args], capture_output=True, text=True, cwd=ROOT)


class SteerTest(unittest.TestCase):
    def test_target(self):
        g = steer("Choose the angle so it lands 30 m away.")
        self.assertEqual((g.observable, g.mode, g.target, g.control), ("range", "target", 30.0, "angle"))
        self.assertEqual(g.words["target"], "30 m")
        self.assertEqual(g.unread, [])

    def test_extreme(self):
        g = steer("At what angle does it land farthest?")
        self.assertEqual((g.observable, g.mode, g.control), ("range", "max", "angle"))
        self.assertEqual(steer("Highest.").observable, "z_max")

    def test_units_and_bounds(self):
        g = steer("Reach 5 m high by changing the speed between 1 and 30 m/s.")
        self.assertEqual((g.observable, g.target, g.control, g.bounds), ("z_max", 5.0, "speed", (1.0, 30.0)))
        g = steer("How stiff must the spring be for a period of 1 s?")
        self.assertEqual((g.observable, g.target, g.control), ("period", 1.0, "stiffness"))
        self.assertEqual(steer("hit the ground at 10 m/s").observable, "speed")

    def test_review_regressions(self):
        self.assertEqual(steer("Hit the ground at 10 m/s by changing the launch speed.").control, "speed")
        self.assertEqual(steer("Reach 5 m high, between 1 and 3 m.").control, "height")
        self.assertEqual(steer("Make ball2 land 3 m away.", {"ball1", "ball2"}).body, "ball2")
        self.assertEqual(steer("Reach a height of 5 m before landing.").observable, "z_max")
        g = steer("Set the launch speed for the maximum height.")
        self.assertEqual((g.observable, g.mode, g.control), ("z_max", "max", "speed"))
        g = steer("Land in the shortest time.")
        self.assertEqual((g.observable, g.mode), ("t", "min"))

    def test_unread(self):
        self.assertIn("quokka", steer("Land 30 m away like a quokka.").unread)
        with self.assertRaises(ValueError):
            steer("hello world")


class FlowTest(unittest.TestCase):
    def test_aim(self):
        xml, tree, obs, f = flow(THROW, "Choose the angle so it lands 30 m away.")
        self.assertTrue(f.reached)
        self.assertAlmostEqual(f.best.observed, 30, delta=0.03)
        self.assertEqual(validate(tree), [])
        self.assertEqual(f.best.universe, tree_id(tree))
        self.assertEqual(f.type1, tree_id(read(THROW)[0]))
        ball = next(n for n in tree.walk() if n.id == "ball")
        self.assertEqual(ball.read["velocity"], "steer: Choose the angle so it lands 30 m away.")
        vx, _, vz = ball.attrs["velocity"]
        self.assertAlmostEqual(math.hypot(vx, vz), 20, places=9)
        # two roots (low and high trajectory); the one nearer the 60° start wins
        self.assertGreater(f.best.control, 45)
        self.assertEqual(len(f.alternatives), 1)
        self.assertLess(f.alternatives[0].control, 45)

    def test_farthest(self):
        _, _, _, f = flow("A ball is thrown at 20 m/s at 30 degrees.", "At what angle does it land farthest?")
        self.assertEqual(f.control, "angle")
        self.assertAlmostEqual(f.best.control, 45, delta=0.5)

    def test_period(self):
        _, _, _, f = flow("A simple pendulum of length 2 m with a 1 kg bob is released from 10 degrees.", "A period of 2 s.")
        self.assertEqual(f.control, "length")
        self.assertAlmostEqual(f.best.control, 9.80665 / math.pi**2, delta=0.02)
        _, _, _, f = flow("A 1 kg block on a frictionless table is attached to a spring with k = 25 N/m and stretched 0.2 m.",
                          "How stiff must the spring be for a period of 1 s?")
        self.assertAlmostEqual(f.best.control, 4 * math.pi**2, delta=0.2)

    def test_drop(self):
        _, tree, _, f = flow("A ball falls from 10 m.", "From what height must it be dropped to hit the ground at 10 m/s?")
        self.assertEqual(f.control, "height")
        self.assertTrue(f.reached)
        self.assertAlmostEqual(f.best.observed, 10, delta=0.01)

    def test_unreachable(self):
        _, _, _, f = flow("A ball is thrown at 20 m/s at 30 degrees.", "Land 1000 m away by changing the angle.")
        self.assertFalse(f.reached)
        self.assertAlmostEqual(f.best.control, 45, delta=0.5)

    def test_coarse_target_not_reached(self):
        _, tree, _, f = flow("A ball falls from 10 m with dt = 0.1 s.", "Hit the ground at 10 m/s.")
        self.assertEqual(tree.attrs["dt"], 0.1)
        self.assertGreater(abs(f.best.observed - 10), 0.01)
        self.assertFalse(f.reached)

    def test_wall_is_not_a_landing(self):
        _, _, _, f = flow("A ball is thrown at 20 m/s at 30 degrees toward a wall 10 m away.", "Land 5 m away.")
        self.assertIsNone(f.thoughts[0].observed)
        self.assertTrue(f.reached)

    def test_two_body_spring(self):
        _, _, _, f = flow("Two balls of 1 kg are joined by a spring with k = 10 N/m.", "A period of 1 s.")
        self.assertEqual(f.body, "ball2")
        self.assertAlmostEqual(f.best.control, 4 * math.pi**2 * 0.5, delta=0.1)

    def test_named_first_endpoint_period(self):
        scene = "Two balls of 1 kg are joined by a spring with k = 10 N/m."
        _, _, _, f = flow(scene, "A period of 1 s for ball1 by changing the stiffness.")
        self.assertEqual(f.body, "ball1")
        self.assertAlmostEqual(f.best.control, 4 * math.pi**2 * 0.5, delta=0.1)
        _, _, _, f = flow(scene, "A period of 1 s for ball1 by changing the mass.")
        mu = 10 / (4 * math.pi**2)
        self.assertTrue(f.reached)
        self.assertAlmostEqual(f.best.control, mu / (1 - mu), delta=0.01)

    def test_zero_stiffness_bound(self):
        _, _, _, f = flow("A 1 kg block on a frictionless table is attached to a spring with k = 25 N/m and stretched 0.2 m.",
                          "A period of 1 s, stiffness between 0 and 100 N/m.")
        self.assertEqual(f.bounds, (0.0, 100.0))
        self.assertAlmostEqual(f.best.control, 4 * math.pi**2, delta=0.2)

    def test_read_t_end_is_kept(self):
        _, tree, obs, f = flow("A ball is thrown at 20 m/s at 30 degrees. Simulate for 1 s.", "Land 30 m away.")
        self.assertEqual(tree.attrs["t_end"], 1.0)
        self.assertFalse(f.reached)
        self.assertLessEqual(obs["bodies"]["ball"]["first_contact"]["t"], 1.0)

    def test_start_already_meets_target(self):
        target = flow("A ball is thrown at 20 m/s at 30 degrees.", "Land 1 m away.")[3].thoughts[0].observed
        _, tree, _, f = flow("A ball is thrown at 20 m/s at 30 degrees.", f"Land {target} m away by changing the angle.")
        self.assertIs(f.best, f.thoughts[0])
        self.assertEqual(f.best.universe, f.type1)

    def test_leftward_range(self):
        tree, _ = read("A ball is thrown at 20 m/s at 30 degrees.")
        ball = next(n for n in tree.walk() if n.id == "ball")
        vx, vy, vz = ball.attrs["velocity"]
        ball.set("velocity", [-vx, vy, vz])
        o, _ = observe(tree, "ball", "range")
        self.assertGreater(o, 30)

    def test_second_collider_speed(self):
        tree, _ = read("A 1 kg ball moving at 2 m/s hits a 1 kg ball at rest.")
        self.assertAlmostEqual(observe(tree, "ball2", "speed")[0], 2.0, places=6)

    def test_zero_range_target(self):
        _, _, _, f = flow("A ball is thrown at 20 m/s at 30 degrees.", "Land 0 m away by changing the angle.")
        self.assertTrue(f.reached)

    def test_fluid_dt_follows_mass(self):
        tree, _ = read("A 5 mm steel marble falls through honey from 0.5 m.")
        dt = tree.attrs["dt"]
        light = rewrite(tree, "marble", "mass", 0.01 * next(n for n in tree.walk() if n.id == "marble").attrs["mass"], "lighter")
        self.assertLess(light.attrs["dt"], dt)

    def test_zero_upper_bound_unit(self):
        self.assertAlmostEqual(steer("Land 5 m away with an angle between -1 and 0 rad.").bounds[0], -57.29577951308232)

    def test_shallow_root_next_to_unobserved(self):
        _, _, _, f = flow("A ball is thrown from the ground at 20 m/s at 10 degrees with a time step of 0.0005 s.",
                          "Land 10 m away by changing the angle.")
        self.assertTrue(f.reached)
        self.assertLess(f.best.control, 10)

    def test_slow_wall_impact(self):
        _, _, _, f = flow("A ball is thrown at 2 m/s toward a wall 10 m away.", "Hit it at 0.5 m/s by changing the speed.")
        self.assertTrue(f.reached)
        self.assertAlmostEqual(f.best.observed, 0.5, places=3)

    def test_upper_bound_takes_lower_unit(self):
        self.assertAlmostEqual(steer("Land 5 m away with an angle between 0.1 rad and 0.5.").bounds[1], 28.64788975654116)

    def test_unitless_bounds_unread(self):
        g = steer("Land 30 m away between 1 and 2.")
        self.assertIsNone(g.bounds)
        self.assertEqual(g.unread, ["1", "2"])

    def test_slow_collision(self):
        _, _, _, f = flow("A 1 kg ball moving at 2 m/s hits a 1 kg ball at rest.", "Hit it at 0.2 m/s by changing the speed.")
        self.assertTrue(f.reached)

    def test_fast_collision(self):
        _, _, _, f = flow("A 5 mm steel marble moving at 2 m/s hits a 5 mm steel marble at rest.",
                          "Hit it at 15 m/s by changing the speed between 10 and 20 m/s.")
        self.assertTrue(f.reached)

    def test_minimum_time(self):
        g = steer("Land in the minimum time.")
        self.assertEqual((g.observable, g.mode), ("t", "min"))

    def test_mixed_unit_bounds_unread(self):
        g = steer("Land 30 m away with the angle between 5 m/s and 45 degrees.")
        self.assertIsNone(g.bounds)
        self.assertEqual(g.unread, ["5 m/s", "45 degrees"])

    def test_negative_speed_bounds(self):
        with self.assertRaises(ValueError):
            flow("A ball is thrown up at 10 m/s.", "Reach a height of 2 m by changing the speed between -10 and 10 m/s.")

    def test_extreme_nearest_observable(self):
        g = steer("Maximize the range by adjusting the angle of flight.")
        self.assertEqual((g.observable, g.mode, g.control), ("range", "max", "angle"))

    def test_period_metre_bounds_steer_length(self):
        g = steer("A period of 1 s between 0.2 and 2 m.")
        self.assertEqual((g.control, g.bounds), ("length", (0.2, 2.0)))

    def test_body_nearest_control(self):
        names = {"ball1", "ball2"}
        for text in ("Hit ball2 at 1 m/s by changing the speed of ball1.", "Change the speed of ball1 so ball2 is hit at 1 m/s."):
            g = steer(text, names)
            self.assertEqual((g.body, g.control), ("ball1", "speed"))
        self.assertEqual(steer("Hit ball2 at 1 m/s.", names).body, "ball2")

    def test_cued_height_not_target(self):
        g = steer("Adjust the height for 10 m of travel.")
        self.assertEqual((g.observable, g.control), ("range", "height"))

    def test_rejected_bound_not_target(self):
        g = steer("Minimize the range with the angle between 5 m/s and 45 degrees.")
        self.assertEqual((g.observable, g.mode, g.target), ("range", "min", None))

    def test_peak_ignores_wall(self):
        _, tree, _, f = flow("A ball is thrown at 20 m/s toward a wall 10 m away.", "Reach the highest point.")
        self.assertAlmostEqual(f.best.control, 90.0, places=1)
        self.assertLess(tree.attrs["t_end"], 10)

    def test_lowest_impact_speed(self):
        g = steer("Find the lowest impact speed by changing the launch angle.")
        self.assertEqual((g.observable, g.mode, g.control), ("speed", "min", "angle"))
        self.assertEqual(steer("The lowest point.").observable, "z_max")

    def test_damped_spring_period(self):
        _, _, _, f = flow("A 1 kg block on a frictionless table is attached to a spring with k = 40 N/m "
                          "and damping 12 kg/s, stretched 0.1 m.", "A period of 3 s.")
        self.assertTrue(f.reached)

    def test_zero_gravity_floor(self):
        _, _, _, f = flow("In zero gravity, a ball is thrown downward at 2 m/s from 10 m above the floor.",
                          "Hit the floor at 0.5 m/s.")
        self.assertTrue(f.reached)

    def test_exact_root_listed_once(self):
        _, _, _, f = flow(THROW, "Land 30 m away by changing the angle.")
        x = next(th.observed for th in f.thoughts[1:-1] if th.observed)
        _, _, _, f = flow(THROW, f"Land {x!r} m away by changing the angle.")
        controls = [f.best.control] + [a.control for a in f.alternatives]
        self.assertEqual(len(controls), len(set(controls)))

    def test_minimum_landing_time(self):
        g = steer("Find the minimum landing time by changing the angle.")
        self.assertEqual((g.observable, g.mode, g.control), ("t", "min", "angle"))

    def test_held_control_not_steered(self):
        for text in ("Keep the launch speed fixed and adjust the angle to land 30 m away.",
                     "Hold the speed constant and change the angle so it lands 30 m away."):
            g = steer(text)
            self.assertEqual((g.control, g.unread), ("angle", []))

    def test_slow_fluid_landing(self):
        _, _, _, f = flow("A 5 mm steel marble falls through glycerine from 0.5 m onto the floor.",
                          "Land in 20 s by changing the height.")
        self.assertTrue(f.reached)

    def test_air_drop_horizon(self):
        tree, _ = read("A steel ball is dropped from 2 m onto the floor in air.")
        t = rewrite(tree, next(b.id for b in tree.walk() if b.kind == "body" and not b.attrs.get("static")), "height", 1.0, "steer")
        self.assertLess(t.attrs["t_end"], 20)

    def test_held_quantity_not_target(self):
        for text in ("Keep the speed at 20 m/s and adjust the angle to land 30 m away.",
                     "Land 30 m away with the speed fixed at 20 m/s."):
            g = steer(text)
            self.assertEqual((g.observable, g.target, g.unread), ("range", 30.0, []))

    def test_default_control_skips_held(self):
        _, _, _, f = flow(THROW, "Land 30 m away while keeping the speed fixed.")
        self.assertEqual((f.control, f.reached), ("angle", True))

    def test_start_splits_roots(self):
        sc = "A ball is thrown at 20 m/s at 35.4 degrees from a 20 m cliff."
        _, _, _, f = flow(sc, "Land 57.3 m away by changing the angle.")
        self.assertTrue(f.alternatives)
        _, _, _, f = flow(sc, "Land 57.1 m away by changing the angle.")
        self.assertLess(abs(f.best.control - 35.4), 4)

    def test_body_nearest_read_control(self):
        g = steer("Hit ball2 at an impact speed of 2 m/s by changing the launch speed of ball1.", {"ball1", "ball2"})
        self.assertEqual((g.body, g.control), ("ball1", "speed"))

    def test_held_angle_keeps_target(self):
        g = steer("Keep the angle fixed and land 30 m away.")
        self.assertEqual((g.observable, g.target, g.held), ("range", 30.0, ["angle"]))

    def test_apex_without_floor(self):
        tree, _ = read("A ball is thrown straight up at 20 m/s in air.")
        bid = next(b.id for b in tree.walk() if b.kind == "body" and not b.attrs.get("static"))
        t = rewrite(tree, bid, "speed", 100.0, "steer")
        self.assertGreater(t.attrs["t_end"], 100 / 9.80665)

    def test_read_dt_bounds_t_end(self):
        tree, _ = read("A 5 mm steel marble falls through glycerine from 0.5 m onto the floor. Use dt = 0.001 s.")
        t = rewrite(tree, "marble", "mass", 1e-6, "steer")
        self.assertEqual(t.attrs["dt"], tree.attrs["dt"])
        self.assertGreaterEqual(t.attrs["t_end"], tree.attrs["t_end"])

    def test_xml(self):
        xml, tree, _, f = flow(THROW, "Land 30 m away by changing the angle.")
        u = ET.fromstring(xml)
        self.assertEqual(u.get("id"), tree_id(tree))
        self.assertEqual([c.tag for c in u], ["read", "tree", "mechanics", "observe", "unread", "flow"])
        fl = u.find("flow")
        self.assertEqual((fl.get("runtime"), fl.get("control"), fl.get("reached")), ("type2", "angle", "true"))
        self.assertEqual(len(fl.findall("think")), len(f.thoughts))
        self.assertEqual(fl.findall("think")[0].get("angle"), "60")
        self.assertEqual(fl.find("steer").text, "Land 30 m away by changing the angle.")

    def test_cannot_steer(self):
        with self.assertRaises(ValueError):
            flow("A ball falls from 2 m.", "How stiff must it be for a period of 1 s?")

    def test_cli(self):
        r = water("flow", "A ball falls from 2 m.", "How stiff must it be for a period of 1 s?")
        self.assertEqual(r.returncode, 2)
        self.assertIn("on no spring", r.stderr)

    def test_slide_stopping_distance(self):
        _, _, _, f = flow("A 65 kg block slides at 3 m/s on a steel floor.", "Slide 2 m by changing the speed.")
        self.assertTrue(f.reached)
        expected_v = math.sqrt(2 * math.sqrt(0.35 * 0.6) * 9.80665 * 2.0)
        self.assertAlmostEqual(f.best.control, expected_v, delta=0.02)
        self.assertAlmostEqual(f.best.observed, 2.0, delta=0.01)

    def test_viscous_floor_coasting(self):
        _, _, _, f = flow("A 2 cm tungsten sphere rolls at 4 m/s on a concrete floor through oil.", "Travel 1.5 m by changing the speed.")
        self.assertTrue(f.reached)
        self.assertAlmostEqual(f.best.observed, 1.5, delta=0.01)

    def test_unstopped_slide_is_unobserved(self):
        t, _ = read("A 1 kg block slides at 5 m/s on a steel floor for 0.1 s.")
        self.assertIsNone(observe(t, "block", "range")[0])

    def test_examples_are_current(self):
        """examples/flow-*/ is exactly what `water flow --out` writes today."""
        self.assertTrue(FLOWS)
        for d in FLOWS:
            with tempfile.TemporaryDirectory() as t:
                r = water("flow", (d / "prompt.txt").read_text().strip(), (d / "steer.txt").read_text().strip(), "--out", t)
                self.assertEqual(r.returncode, 0, r.stderr)
                for f in ("tree.json", "universe.xml", "universe.verse"):
                    self.assertEqual((Path(t) / f).read_text(), (d / f).read_text(), f"{d.name}/{f}")


if __name__ == "__main__":
    unittest.main()
