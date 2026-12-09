"""The engine against closed-form mechanics."""

import math
import unittest

from water.mechanics import _overlap, simulate, submerged, world
from water.read import read
from water.tree import Node

G = 9.80665


def run(text, **over):
    t, _ = read(text)
    t.attrs.update(over)
    return simulate(t)[0]


class MechanicsTest(unittest.TestCase):
    def test_free_fall_is_exact(self):
        u = Node("universe", "u", {"dt": 0.01, "t_end": 3.0})
        u.children.append(Node("field", "gravity", {"type": "gravity", "g": [0, 0, -G]}))
        b = Node("body", "p", {"mass": 1.0, "position": [0, 0, 0], "velocity": [3.0, 0, 4.0]})
        b.children.append(Node("shape", "p.shape", {"type": "point"}))
        u.children.append(b)
        o = simulate(u)[0]["bodies"]["p"]
        self.assertAlmostEqual(o["position"][0], 9.0, places=9)
        self.assertAlmostEqual(o["position"][2], 4.0 * 3 - G * 9 / 2, places=9)
        self.assertAlmostEqual(o["velocity"][2], 4.0 - G * 3, places=9)

    def test_drop_time_and_bounce(self):
        o = run("A 2 kg steel ball is dropped from 10 m onto a wooden floor.")
        ball = o["bodies"]["ball"]
        fc = ball["first_contact"]
        h = 10 - 0.039327
        self.assertAlmostEqual(fc["t"], math.sqrt(2 * h / G), delta=2e-3)
        self.assertAlmostEqual(fc["speed"], math.sqrt(2 * G * h), delta=0.02)
        c = [e["speed"] for e in o["events"]]
        self.assertAlmostEqual(c[1] / c[0], math.sqrt(0.8 * 0.5), delta=0.01)

    def test_projectile_range_on_the_moon(self):
        fc = run("A ball is thrown at 20 m/s at 45 degrees on the Moon.")["bodies"]["ball"]["first_contact"]
        self.assertAlmostEqual(fc["range"], 400 / 1.62, delta=0.05)
        self.assertAlmostEqual(fc["t"], 2 * 20 * math.sin(math.pi / 4) / 1.62, delta=2e-3)

    def test_pendulum_period(self):
        o = run("A simple pendulum of length 2 m with a 1 kg bob is released from 10 degrees.")
        th = math.radians(10)
        T = 2 * math.pi * math.sqrt(2 / G) * (1 + th**2 / 16 + 11 * th**4 / 3072)
        self.assertAlmostEqual(o["bodies"]["bob"]["period"], T, delta=3e-3)
        self.assertLess(abs(o["energy"]["end"] / o["energy"]["start"] - 1), 0.01)

    def test_spring_period_and_energy(self):
        o = run("A 1 kg block on a frictionless table is attached to a spring with k = 25 N/m and stretched 0.2 m.")
        self.assertAlmostEqual(o["bodies"]["block"]["period"], 2 * math.pi / 5, delta=2e-3)
        self.assertAlmostEqual(o["energy"]["end"], o["energy"]["start"], places=4)

    def test_collision_restitution_and_momentum(self):
        o = run("Two 1 kg rubber balls collide head-on at 2 m/s each.")
        v1, v2 = o["bodies"]["ball1"]["velocity"][0], o["bodies"]["ball2"]["velocity"][0]
        self.assertAlmostEqual(v1 + v2, 0, places=9)
        self.assertAlmostEqual(v2 - v1, 0.85 * 4, places=6)

    def test_incline_with_friction(self):
        o = run("A 2 kg wooden block slides down a 30 degree ramp.")
        th, mu = math.radians(30), math.sqrt(0.4 * 0.7)
        a = G * (math.sin(th) - mu * math.cos(th))
        v = o["bodies"]["block"]["velocity"]
        self.assertAlmostEqual(math.hypot(v[0], v[2]), a * 5, delta=0.01)

    def test_floating_wood(self):
        t, _ = read("A wooden ball of radius 10 cm is dropped into a pool of water.")
        _, samples = simulate(t, trace_every=10)
        w = world(t)
        b, fl = w.by_id["ball"], w.fluids[0]
        frac = []
        for _, rows in samples:
            b.x = rows[0][1]
            frac.append(submerged(b, fl) / b.vol)
        self.assertAlmostEqual(sum(frac) / len(frac), 600 / 997, delta=0.02)

    def test_terminal_velocity_in_honey(self):
        v = run("A 5 mm steel marble falls through honey from 0.5 m.")["bodies"]["marble"]["velocity"][2]
        vt = 2 / 9 * (7850 - 1420) * G * 0.0025**2 / 10
        self.assertAlmostEqual(-v, vt, delta=vt * 0.02)


    def test_tiny_marble_in_honey_is_stable(self):
        v = run("A 1 mm steel marble falls through honey.")["bodies"]["marble"]["velocity"][2]
        vt = 2 / 9 * (7850 - 1420) * G * 0.0005**2 / 10
        self.assertAlmostEqual(-v, vt, delta=vt * 0.02)

    def test_diverging_simulation_raises(self):
        with self.assertRaises(ValueError):
            run("A 1 mm steel marble falls through honey.", dt=0.001)

    def test_ball_beside_box_does_not_touch(self):
        t, _ = read("A ball and a block collide.")
        w = world(t)
        ball, block = (next(b for b in w.bodies if b.id == i) for i in ("ball", "block"))
        block.x, ball.x = [0, 0, 0], [0.25, 0, 0.06]
        self.assertIsNone(_overlap(block, ball))
        ball.x = [0.15, 0, 0.06]
        n, depth = _overlap(block, ball)
        self.assertEqual(n, [1, 0, 0])
        self.assertAlmostEqual(depth, 0.05)

    def test_wall_bounce(self):
        o = run("A ball rolls toward a wall at 2 m/s.")
        self.assertLess(o["bodies"]["ball"]["velocity"][0], 0)


    def test_stiff_spring_is_stable(self):
        o = run("A 0.1 kg block on a frictionless table is attached to a spring with k = 1000000 N/m and stretched 1 mm.")
        self.assertAlmostEqual(o["bodies"]["block"]["period"], 2 * math.pi * math.sqrt(0.1 / 1e6), delta=2e-5)

    def test_run_ends_at_t_end(self):
        o = run("A ball is dropped from 10 m.", t_end=0.0105)
        self.assertEqual(o["steps"], 11)
        self.assertAlmostEqual(o["bodies"]["ball"]["position"][2], 10 - G * 0.0105**2 / 2, places=12)

    def test_large_angle_pendulum_period(self):
        o = run("A 2 m pendulum is released from 120 degrees.")
        self.assertAlmostEqual(o["bodies"]["bob"]["period"], 3.9, delta=0.15)

    def test_fast_small_balls_collide(self):
        o = run("Two 1 cm balls collide head-on at 30 m/s each.")
        self.assertTrue(any({e.get("a"), e.get("b")} == {"ball1", "ball2"} for e in o["events"]))
        self.assertLess(o["bodies"]["ball1"]["velocity"][0], 0)

    def test_heavily_damped_spring_is_stable(self):
        o = run("A 1 kg block on a frictionless table is attached to a spring with k = 100 N/m and damping 5000 kg/s, stretched 0.1 m.")
        x = o["bodies"]["block"]["position"][0]
        self.assertTrue(0 < x < 0.1)

    def test_fast_ball_through_water_is_stable(self):
        o = run("A 1 mm steel ball is launched at 100 m/s through water.")
        self.assertLess(abs(o["bodies"]["ball"]["velocity"][2]), 1.0)

    def test_elastic_bounce_keeps_speed(self):
        o = run("A rubber ball is dropped from 2 m and bounces elastically.")
        hits = [e["speed"] for e in o["events"] if e.get("b") == "ground"]
        self.assertAlmostEqual(hits[1], hits[0], delta=0.02 * hits[0])

    def test_gentle_wall_impact_bounces(self):
        o = run("A ball rolls toward a wall at 0.01 m/s from 0.01 m away.")
        self.assertTrue(any(e.get("b") == "wall" for e in o["events"]))
        self.assertLess(o["bodies"]["ball"]["velocity"][0], 0)

    def test_period_of_drifting_spring_pair(self):
        t, _ = read("Two 1 kg blocks connected by a spring with k = 50 N/m on a frictionless table, stretched 0.2 m, move at 3 m/s.")
        obs, _ = simulate(t)
        self.assertAlmostEqual(obs["bodies"]["block2"]["period"], 2 * math.pi * math.sqrt(0.5 / 50), places=2)

    def test_trace_samples_every_nth_step(self):
        t, _ = read("A ball is dropped from 1 m for 4 ms with a time step of 1 ms.")
        _, samples = simulate(t, trace_every=2)
        self.assertEqual([round(s[0], 6) for s in samples], [0.002, 0.004])

    def test_friction_stop_never_moves_backward(self):
        t, _ = read("A block slides at 0.01 m/s on a wooden floor with a time step of 10 ms.")
        self.assertGreaterEqual(simulate(t)[0]["bodies"]["block"]["position"][0], 0.0)

    def test_two_walls_bounces_back_and_forth(self):
        o = run("A rubber ball bounces between two concrete walls 2 m apart at 4 m/s.")
        hits = [(e["b"], e["speed"]) for e in o["events"] if e["b"] in ("wall1", "wall2")]
        self.assertGreaterEqual(len(hits), 4)
        self.assertEqual([h[0] for h in hits[:4]], ["wall2", "wall1", "wall2", "wall1"])
        self.assertAlmostEqual(hits[1][1] / hits[0][1], math.sqrt(0.85 * 0.7), delta=1e-3)


if __name__ == "__main__":
    unittest.main()
