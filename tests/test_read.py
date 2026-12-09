import math
import unittest

from water.mechanics import simulate
from water.read import read
from water.tree import bodies, tree_id, validate


def body(tree, bid):
    return next(b for b in bodies(tree) if b.id == bid)


def part(node, kind):
    return next(c for c in node.children if c.kind == kind)


class ReadTest(unittest.TestCase):
    def test_drop(self):
        t, unread = read("A 2 kg steel ball is dropped from 10 m onto a wooden floor.")
        self.assertEqual(unread, [])
        self.assertEqual(validate(t), [])
        ball = body(t, "ball")
        self.assertEqual(ball.attrs["mass"], 2)
        self.assertEqual(ball.attrs["position"], [0, 0, 10])
        self.assertEqual(ball.read["mass"], "2 kg")
        self.assertEqual(part(ball, "material").attrs["name"], "steel")
        self.assertEqual(part(body(t, "ground"), "material").attrs["name"], "wood")

    def test_units_and_word_numbers(self):
        t, _ = read("Two 500 g balls collide head-on at 36 km/h each.")
        a, b = body(t, "ball1"), body(t, "ball2")
        self.assertAlmostEqual(a.attrs["mass"], 0.5)
        self.assertAlmostEqual(a.attrs["velocity"][0] - b.attrs["velocity"][0], 20.0)

    def test_planet(self):
        t, _ = read("A ball is thrown at 20 m/s at 45 degrees on the Moon.")
        g = next(c for c in t.children if c.id == "gravity")
        self.assertEqual(g.attrs["g"], [0, 0, -1.62])
        v = body(t, "ball").attrs["velocity"]
        self.assertAlmostEqual(v[0], v[2])

    def test_pendulum_is_a_rod(self):
        t, _ = read("A simple pendulum of length 2 m with a 1 kg bob is released from 10 degrees.")
        rod = next(c for c in t.children if c.kind == "joint")
        self.assertEqual((rod.attrs["type"], rod.attrs["length"]), ("rod", 2))

    def test_spring(self):
        t, unread = read("A 1 kg block on a frictionless table is attached to a spring with k = 25 N/m and stretched 0.2 m.")
        self.assertEqual(unread, [])
        spring = next(c for c in t.children if c.kind == "joint")
        self.assertEqual(spring.attrs["stiffness"], 25)
        self.assertEqual(part(body(t, "ground"), "material").attrs["friction"], 0)

    def test_fluid(self):
        t, _ = read("A wooden ball of radius 10 cm is dropped into a pool of water.")
        fl = next(c for c in t.children if c.id == "fluid")
        self.assertEqual(fl.attrs["medium"], "water")
        self.assertAlmostEqual(part(body(t, "ball"), "shape").attrs["radius"], 0.1)

    def test_provenance(self):
        t, _ = read("A ball falls.")
        ball = body(t, "ball")
        self.assertIn("mass", ball.assumed)
        self.assertNotIn("mass", ball.read)
        for n in t.walk():
            self.assertFalse(set(n.read) & set(n.assumed), n.id)

    def test_unread_words_are_returned(self):
        _, unread = read("A purple ball is dropped by a quokka.")
        self.assertIn("purple", unread)
        self.assertIn("quokka", unread)

    def test_deterministic(self):
        s = "Two 1 kg rubber balls collide head-on at 2 m/s each."
        self.assertEqual(tree_id(read(s)[0]), tree_id(read(s)[0]))


    def test_zero_gravity(self):
        t, unread = read("A ball floats in zero gravity.")
        self.assertEqual(next(c for c in t.children if c.id == "gravity").attrs["g"], [0, 0, 0])
        self.assertEqual(unread, [])

    def test_negative_angle(self):
        t, _ = read("A ball is thrown at 10 m/s at -30 degrees from 20 m.")
        self.assertLess(body(t, "ball").attrs["velocity"][2], 0)

    def test_quantities_after_their_noun(self):
        t, _ = read("A ball moving at 3 m/s and a block moving at 1 m/s.")
        self.assertEqual(body(t, "ball").attrs["velocity"][0], 3)
        self.assertEqual(body(t, "block").attrs["velocity"][0], 1)
        t, _ = read("A ball dropped from 2 m and a block dropped from 5 m.")
        self.assertEqual(body(t, "ball").attrs["position"][2], 2)
        self.assertEqual(body(t, "block").attrs["position"][2], 5)

    def test_wall(self):
        t, _ = read("A ball rolls toward a wall at 2 m/s.")
        self.assertEqual(part(body(t, "wall"), "shape").attrs["normal"], [-1, 0, 0])
        self.assertEqual(validate(t), [])

    def test_submerged_keeps_surface(self):
        t, _ = read("A wooden ball is held submerged in a pool of water.")
        self.assertEqual(next(c for c in t.children if c.id == "fluid").attrs["surface"], 0)
        self.assertLess(body(t, "ball").attrs["position"][2], 0)

    def test_drop_onto_ramp(self):
        t, _ = read("A ball is dropped from 5 m above a 30 degree ramp.")
        self.assertEqual(body(t, "ball").attrs["position"], [0, 0, 5])


    def test_each_shares_the_read_speed(self):
        t, _ = read("A ball and a block collide at 2 m/s each.")
        self.assertEqual(body(t, "ball").attrs["velocity"][0], 2)
        self.assertEqual(body(t, "block").attrs["velocity"][0], -2)

    def test_directions_per_body(self):
        t, _ = read("A ball is thrown vertically down at 5 m/s from 20 m.")
        self.assertEqual(body(t, "ball").attrs["velocity"][2], -5)
        t, _ = read("A ball is thrown straight up at 5 m/s and a stone is thrown down at 3 m/s from 10 m.")
        self.assertEqual(body(t, "ball").attrs["velocity"][2], 5)
        self.assertEqual(body(t, "stone").attrs["velocity"][2], -3)

    def test_t_end_covers_every_fall(self):
        t, _ = read("A ball dropped from 2 m and a block dropped from 50 m.")
        self.assertGreater(t.attrs["t_end"], (2 * 50 / 9.80665) ** 0.5)

    def test_stiff_spring_and_step_budget(self):
        from water.read import MAX_STEPS
        t, _ = read("A 0.1 kg block on a frictionless table is attached to a spring with k = 1000000 N/m and stretched 1 mm.")
        self.assertLess(t.attrs["dt"], 2 * 3.14159 * (0.1 / 1e6) ** 0.5 / 10)
        t, _ = read("A 0.1 mm steel marble falls through honey.")
        self.assertLessEqual(t.attrs["t_end"] / t.attrs["dt"], MAX_STEPS * (1 + 1e-9))

    def test_spring_named_in_a_later_sentence(self):
        t, _ = read("A 1 kg block on a frictionless table is attached to a spring. The spring has k = 50 N/m and is stretched 0.3 m.")
        springs = [n for n in t.walk() if n.kind == "joint"]
        self.assertEqual(len(springs), 1)
        self.assertEqual(springs[0].attrs["stiffness"], 50.0)

    def test_density_after_fluid_is_the_fluid(self):
        t, _ = read("A wooden ball floats in water with density 1200 kg/m3.")
        fluid = next(n for n in t.walk() if n.kind == "field" and n.attrs["type"] == "fluid")
        self.assertEqual(fluid.attrs["density"], 1200.0)
        self.assertEqual(part(body(t, "ball"), "material").attrs["density"], 600.0)

    def test_wall_material(self):
        t, _ = read("A ball rolls toward a wooden wall at 2 m/s.")
        self.assertEqual(part(body(t, "wall"), "material").attrs["name"], "wood")
        self.assertNotEqual(part(body(t, "ball"), "material").attrs["name"], "wood")

    def test_elastic_floor(self):
        t, _ = read("A rubber ball is dropped from 2 m and bounces elastically.")
        self.assertEqual(part(body(t, "ground"), "material").attrs["restitution"], 1.0)

    def test_time_step_is_dt(self):
        t, unread = read("A ball is dropped from 10 m for 2 s with a time step of 1 ms.")
        self.assertEqual((t.attrs["dt"], t.attrs["t_end"]), (0.001, 2.0))
        self.assertEqual(unread, [])

    def test_horizontal_launch_above_ramp(self):
        t, _ = read("A ball is launched horizontally at 3 m/s from 2 m above a 30 degree ramp.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [3.0, 0.0, 0.0])

    def test_toward_wall_with_another_body(self):
        t, _ = read("A ball rolls toward a wall at 2 m/s. A box sits on the floor.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [2.0, 0.0, 0.0])
        self.assertEqual(body(t, "box").attrs["velocity"], [0.0, 0.0, 0.0])

    def test_without_air_resistance(self):
        t, unread = read("A ball is thrown at 10 m/s without air resistance.")
        self.assertEqual([n.id for n in t.children if n.kind == "field"], ["gravity"])
        self.assertIn("ground", [n.id for n in t.children])
        self.assertEqual(unread, [])

    def test_unequal_head_on_gap(self):
        t, _ = read("A 1 cm ball and a 10 cm ball collide head-on at 2 m/s each, 1 m apart.")
        a, b = body(t, "ball1"), body(t, "ball2")
        gap = b.attrs["position"][0] - a.attrs["position"][0] - 0.005 - 0.05
        self.assertAlmostEqual(gap, 1.0)

    def test_angle_in_velocity_provenance(self):
        t, _ = read("A ball is thrown at 10 m/s at 45 degrees.")
        self.assertIn("45", body(t, "ball").read["velocity"])

    def test_dt_then_duration(self):
        t, unread = read("A ball is dropped from 10 m, dt 10 ms for 2 s.")
        self.assertEqual((t.attrs["dt"], t.attrs["t_end"]), (0.01, 2.0))
        self.assertEqual(unread, [])

    def test_speeds_respectively(self):
        t, _ = read("A 1 kg ball and a 2 kg ball collide head-on at 3 m/s and 1 m/s respectively.")
        self.assertEqual(body(t, "ball1").attrs["velocity"][0], 3.0)
        self.assertEqual(body(t, "ball2").attrs["velocity"][0], -1.0)

    def test_wall_distance_away(self):
        t, _ = read("A ball rolls toward a wall from 5 m away at 2 m/s.")
        self.assertEqual(body(t, "ball").attrs["position"][2], 0.1)
        self.assertAlmostEqual(body(t, "wall").attrs["position"][0], 5.1)

    def test_spring_keeps_other_body_height(self):
        t, _ = read("A 1 kg block hangs from a spring with k = 50 N/m. A ball is dropped from 3 m.")
        self.assertEqual(body(t, "ball").attrs["position"][2], 3.0)

    def test_air_has_no_surface(self):
        t, _ = read("A light ball floats in air.")
        fluid = next(n for n in t.walk() if n.kind == "field" and n.attrs["type"] == "fluid")
        self.assertNotIn("surface", fluid.attrs)

    def test_the_ball_is_the_same_ball(self):
        t, _ = read("A ball drops from 2 m. The ball hits the floor.")
        self.assertEqual([b.id for b in bodies(t) if not b.attrs.get("static")], ["ball"])

    def test_spring_launch_from_equilibrium(self):
        t, _ = read("A 1 kg block on a frictionless table is attached to a spring with k = 50 N/m and moves at 2 m/s.")
        self.assertEqual(body(t, "block").attrs["position"][0], 0.0)
        self.assertEqual(body(t, "block").attrs["velocity"], [2.0, 0.0, 0.0])

    def test_stone_wall(self):
        t, _ = read("A ball rolls toward a stone wall at 2 m/s.")
        self.assertEqual([b.id for b in bodies(t) if not b.attrs.get("static")], ["ball"])
        self.assertEqual(part(body(t, "wall"), "material").attrs["name"], "stone")

    def test_signed_gravity_points_down(self):
        t, _ = read("A ball is dropped from 5 m with gravity -9.81 m/s^2.")
        g = next(n for n in t.children if n.id == "gravity")
        self.assertEqual(g.attrs["g"], [0.0, 0.0, -9.81])

    def test_spring_ignores_unattached_ball(self):
        t, _ = read("A block is attached to a wall by a spring with k = 50 N/m. A ball is dropped from 3 m.")
        spring = next(c for c in t.children if c.kind == "joint")
        self.assertEqual((spring.attrs["a"], spring.attrs["b"]), ("wall", "block"))
        self.assertEqual(body(t, "ball").attrs["position"][2], 3.0)

    def test_pendulum_length_after_from(self):
        t, _ = read("A bob hangs from a 2 m pendulum released from 30 degrees.")
        rod = next(c for c in t.children if c.kind == "joint")
        self.assertEqual(rod.attrs["length"], 2.0)

    def test_up_launch_from_ramp(self):
        t, _ = read("A ball is launched straight up at 5 m/s from a 30 degree ramp.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [0.0, 0.0, 5.0])

    def test_stretched_to_length(self):
        t, _ = read("A spring with rest length 0.5 m and k = 50 N/m is stretched to 0.7 m with a 1 kg block on a frictionless table.")
        self.assertAlmostEqual(body(t, "block").attrs["position"][0], 0.2)

    def test_launch_angle_beside_ramp(self):
        t, _ = read("A ball is launched at 10 m/s at 45 degrees toward a 20 degree ramp.")
        ramp = next(n for n in t.walk() if n.id == "incline.shape")
        self.assertAlmostEqual(ramp.attrs["normal"][0], math.sin(math.radians(20)))
        vx, _, vz = body(t, "ball").attrs["velocity"]
        self.assertAlmostEqual(vx, vz)

    def test_launch_angle_beside_pendulum(self):
        t, _ = read("A ball is thrown at 40 degrees at 8 m/s. A 1 kg bob hangs from a 1 m pendulum released from 20 degrees.")
        rod = next(c for c in t.children if c.kind == "joint")
        self.assertEqual(rod.attrs["b"], "bob")
        self.assertAlmostEqual(body(t, "bob").attrs["position"][0], math.sin(math.radians(20)))
        vx, _, vz = body(t, "ball").attrs["velocity"]
        self.assertAlmostEqual(vz / vx, math.tan(math.radians(40)))

    def test_head_on_keeps_height(self):
        t, _ = read("Two balls collide head-on at 3 m/s each, 2 m above the floor, 1 m apart.")
        self.assertEqual(body(t, "ball1").attrs["position"][2], 2.0)
        self.assertEqual(body(t, "ball2").attrs["position"][2], 2.0)

    def test_wall_distance_from_mover(self):
        t, _ = read("A ball rolls at 2 m/s toward a wall 3 m away. A box sits on the floor.")
        self.assertAlmostEqual(body(t, "wall").attrs["position"][0], 3.1)

    def test_thousands_separator(self):
        t, _ = read("A 1 kg block on a frictionless table is attached to a spring with k = 1,000 N/m and stretched 0.1 m.")
        spring = next(c for c in t.children if c.kind == "joint")
        self.assertEqual(spring.attrs["stiffness"], 1000.0)

    def test_pendulum_launch_speed(self):
        t, _ = read("A 1 kg bob on a 1 m pendulum released from 0 degrees is pushed at 2 m/s.")
        self.assertEqual(body(t, "bob").attrs["velocity"], [2.0, 0.0, 0.0])

    def test_frictionless_wall_keeps_floor_friction(self):
        t, _ = read("A wooden block slides at 2 m/s on a wooden floor toward a frictionless wall 3 m away.")
        mats = {n.id: n.attrs["friction"] for n in t.walk() if n.kind == "material"}
        self.assertEqual(mats["wall.material"], 0.0)
        self.assertGreater(mats["ground.material"], 0.0)

    def test_floor_hit_is_not_body_collision(self):
        t, _ = read("A ball is dropped from 2 m and hits the floor. A block rests on the floor.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [0.0, 0.0, 0.0])
        self.assertLess(body(t, "block").attrs["position"][2], 1.0)

    def test_pendulum_takes_named_bob(self):
        t, _ = read("A ball is dropped from 3 m. A 1 kg bob hangs from a 1 m pendulum released from 20 degrees.")
        rod = next(c for c in t.children if c.kind == "joint")
        self.assertEqual(rod.attrs["b"], "bob")
        self.assertEqual(body(t, "ball").attrs["position"][2], 3.0)

    def test_speed_before_toward_belongs_to_mover(self):
        t, _ = read("A ball rolls at 2 m/s toward a block.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [2.0, 0.0, 0.0])
        self.assertEqual(body(t, "block").attrs["velocity"], [0.0, 0.0, 0.0])

    def test_stiff_spring_keeps_fall_time(self):
        t, _ = read("A 1 kg block hangs from a spring with k = 10000 N/m. A ball is dropped from 5 m.")
        self.assertGreater(t.attrs["t_end"], math.sqrt(2 * 5 / 9.81))

    def test_speed_before_while_clause(self):
        t, _ = read("A ball moves at 2 m/s while a block moves at 1 m/s.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [2.0, 0.0, 0.0])
        self.assertEqual(body(t, "block").attrs["velocity"], [1.0, 0.0, 0.0])

    def test_each_speed_without_collision(self):
        t, _ = read("A ball and a block move at 2 m/s each.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [2.0, 0.0, 0.0])
        self.assertEqual(body(t, "block").attrs["velocity"], [2.0, 0.0, 0.0])

    def test_quoted_static_is_not_static(self):
        t, _ = read("A ball is dropped from 2 m.")
        body(t, "ground").attrs["static"] = "false"
        self.assertTrue(any(e.startswith("ground:") for e in validate(t)))

    def test_each_speed_stays_in_its_sentence(self):
        t, _ = read("Two balls move at 2 m/s each. A block is dropped from 3 m.")
        self.assertEqual(body(t, "ball2").attrs["velocity"], [2.0, 0.0, 0.0])
        self.assertEqual(body(t, "block").attrs["velocity"], [0.0, 0.0, 0.0])

    def test_inelastic_wall_keeps_its_restitution(self):
        t, _ = read("A ball bounces elastically on the floor and hits an inelastic wall.")
        mats = {n.id: n.attrs["restitution"] for n in t.walk() if n.kind == "material"}
        self.assertEqual(mats["wall.material"], 0.0)
        self.assertEqual(mats["ground.material"], 1.0)

    def test_ramp_run_covers_upward_launch(self):
        t, _ = read("A ball is launched straight up at 30 m/s from 2 m above a ramp.")
        self.assertGreater(t.attrs["t_end"], 2 * 30 / 9.81)

    def test_submerged_starts_inside_shallow_pool(self):
        t, _ = read("A steel ball is submerged in a pool of water 0.5 m deep.")
        self.assertGreater(body(t, "ball").attrs["position"][2], -0.5)

    def test_speed_after_toward_target_goes_to_roller(self):
        t, _ = read("A ball rolls toward a block at 2 m/s.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [2.0, 0.0, 0.0])
        self.assertEqual(body(t, "block").attrs["velocity"], [0.0, 0.0, 0.0])

    def test_plural_respectively_speeds(self):
        t, _ = read("Two balls collide head-on at 2 m/s and 1 m/s respectively.")
        self.assertEqual(body(t, "ball1").attrs["velocity"][0], 2.0)
        self.assertEqual(body(t, "ball2").attrs["velocity"][0], -1.0)

    def test_slide_down_ramp_follows_slope(self):
        t, _ = read("A block slides down a ramp at 2 m/s.")
        vx, _, vz = body(t, "block").attrs["velocity"]
        self.assertGreater(vx, 0)
        self.assertAlmostEqual(math.hypot(vx, vz), 2.0)

    def test_spring_holds_body_from_its_sentence(self):
        t, _ = read("A block rests on the floor. A ball hangs from a spring.")
        j = next(n for n in t.walk() if n.kind == "joint")
        self.assertEqual(j.attrs["b"], "ball")

    def test_height_below_surface_is_underwater(self):
        t, _ = read("A ball is released from 1 m below the surface of a pool.")
        self.assertEqual(body(t, "ball").attrs["position"][2], -1.0)
        self.assertEqual(body(t, "ball").read["position"], "from 1 m below")

    def test_horizontal_launch_is_per_body(self):
        t, _ = read("A ball is launched horizontally at 5 m/s from a ramp.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [5.0, 0.0, 0.0])
        t, _ = read("A ball is thrown straight up at 5 m/s and a block is launched horizontally at 3 m/s.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [0.0, 0.0, 5.0])
        self.assertEqual(body(t, "block").attrs["velocity"], [3.0, 0.0, 0.0])

    def test_respectively_stays_in_its_sentence(self):
        t, _ = read("A block rests on the floor. A ball and a cube move at 2 m/s and 1 m/s respectively.")
        self.assertEqual(body(t, "block").attrs["velocity"], [0.0, 0.0, 0.0])
        self.assertEqual(body(t, "ball").attrs["velocity"], [2.0, 0.0, 0.0])
        self.assertEqual(body(t, "cube").attrs["velocity"], [1.0, 0.0, 0.0])

    def test_spelled_mass_is_a_mass(self):
        t, _ = read("A two kilogram ball is dropped from 3 m.")
        self.assertEqual(body(t, "ball").attrs["mass"], 2.0)

    def test_inelastic_floor_is_only_the_floor(self):
        t, _ = read("A ball rolls on an inelastic floor and bounces off an elastic wall.")
        mats = {n.id: n.attrs["restitution"] for n in t.walk() if n.kind == "material"}
        self.assertEqual(mats["ground.material"], 0.0)
        self.assertEqual(mats["wall.material"], 1.0)
        self.assertEqual(mats["ball.material"], 0.7)

    def test_tiny_ball_entering_water_runs(self):
        t, _ = read("A 1 mm foam ball is dropped from 2 m into water.")
        simulate(t)

    def test_roles_go_to_named_bodies(self):
        t, _ = read("A block rests on the floor. Two balls collide head-on at 2 m/s.")
        self.assertEqual(body(t, "block").attrs["velocity"], [0.0, 0.0, 0.0])
        self.assertEqual(body(t, "ball1").attrs["velocity"], [2.0, 0.0, 0.0])
        self.assertEqual(body(t, "ball2").attrs["velocity"], [-2.0, 0.0, 0.0])
        t, _ = read("A cube rests on the floor. A ball and a block are connected by a spring.")
        sp = next(n for n in t.walk() if n.kind == "joint")
        self.assertEqual((sp.attrs["a"], sp.attrs["b"]), ("ball", "block"))

    def test_up_does_not_leak_to_other_bodies(self):
        t, _ = read("A ball is thrown straight up at 5 m/s and a block moves at 3 m/s.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [0.0, 0.0, 5.0])
        self.assertEqual(body(t, "block").attrs["velocity"], [3.0, 0.0, 0.0])

    def test_ramp_body_is_the_one_named_with_the_ramp(self):
        t, _ = read("A ball is dropped from 2 m. A block slides down a ramp at 1 m/s.")
        self.assertEqual(body(t, "ball").attrs["position"][2], 2.0)
        v = body(t, "block").attrs["velocity"]
        self.assertGreater(v[0], 0.0)
        self.assertLess(v[2], 0.0)

    def test_submerged_is_per_body(self):
        t, _ = read("A ball is submerged in a pool. A block floats on the water.")
        self.assertEqual(body(t, "ball").attrs["position"][2], -1.0)
        self.assertEqual(body(t, "block").attrs["position"][2], 0.0)

    def test_each_does_not_leak_into_collision(self):
        t, _ = read("Two carts move at 2 m/s each. A ball and a block collide head-on at 3 m/s.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [1.0, 0.0, 0.0])
        self.assertEqual(body(t, "block").attrs["velocity"], [-3.0, 0.0, 0.0])

    def test_ramp_on_floor_slides_to_the_floor(self):
        t, _ = read("A ball rests on the floor. A block slides down a ramp at 1 m/s.")
        b = body(t, "block")
        self.assertGreater(b.attrs["position"][2], 1.0)
        self.assertGreater(b.attrs["velocity"][0], 0.0)
        self.assertGreaterEqual(body(t, "ball").attrs["position"][0], 1.5)

    def test_surface_of_water_is_the_water_surface(self):
        t, _ = read("A ball is dropped from 2 m above the surface of the water.")
        fluid = next(n for n in t.walk() if n.id == "fluid")
        self.assertEqual(fluid.attrs["surface"], 0.0)
        self.assertEqual(body(t, "ball").attrs["position"][2], 2.0)

    def test_at_rest_length_keeps_speed(self):
        t, _ = read("A block on a spring at rest length 0.5 m moves at 2 m/s.")
        self.assertEqual(body(t, "block").attrs["velocity"], [2.0, 0.0, 0.0])

    def test_without_air_resistance_drops_air(self):
        for text in ("A ball moves at 3 m/s through air without air resistance.",
                     "A ball moves at 3 m/s without air resistance through air."):
            t, _ = read(text)
            self.assertFalse(any(n.id == "fluid" for n in t.walk()), text)

    def test_material_on_liquid_surface_is_unread(self):
        t, unread = read("A ball floats on the wooden surface of the water.")
        self.assertFalse(any(n.id == "ground" and n.attrs.get("material") == "wood" for n in t.walk()))
        self.assertIn("wooden", unread)

    def test_frictionless_ramp_keeps_floor_friction(self):
        t, _ = read("A block slides down a frictionless ramp onto a wooden floor.")
        mats = {n.id: n.attrs["friction"] for n in t.walk() if n.kind == "material"}
        self.assertEqual(mats["incline.material"], 0.0)
        self.assertGreater(mats["ground.material"], 0.0)

    def test_resting_collision_target_stays_still(self):
        for text in ("A block rests on the floor. A ball rolls toward the block.",
                     "A block rests on the floor. A ball rolls toward the block at 2 m/s."):
            t, _ = read(text)
            self.assertEqual(body(t, "block").attrs["velocity"], [0.0, 0.0, 0.0], text)
            self.assertNotEqual(body(t, "ball").attrs["velocity"][0], 0.0, text)

    def test_starting_at_rest_length_is_unstretched(self):
        for text in ("A block on a spring starts at rest length 0.5 m.",
                     "A block on a spring is at rest at its rest length of 0.5 m."):
            t, _ = read(text)
            self.assertEqual(body(t, "block").attrs["position"][0], 0.0, text)
            self.assertEqual(body(t, "block").attrs["velocity"], [0.0, 0.0, 0.0], text)

    def test_unicode_minus_angle(self):
        t, _ = read("A ball is launched at 3 m/s at \u221230 degrees from 2 m.")
        self.assertLess(body(t, "ball").attrs["velocity"][2], 0.0)

    def test_spelled_out_one_with_unit(self):
        t, unread = read("A one kilogram ball is dropped from one meter.")
        self.assertEqual(body(t, "ball").attrs["mass"], 1.0)
        self.assertEqual(body(t, "ball").attrs["position"][2], 1.0)
        self.assertEqual(unread, [])

    def test_ramp_body_is_the_one_on_the_ramp(self):
        t, _ = read("A ball rolls toward a wall. A block rests on a ramp.")
        self.assertEqual(body(t, "block").attrs["position"][1], 0.0)
        self.assertEqual(body(t, "ball").attrs["position"][1], 1.5)

    def test_roll_toward_wall_without_speed_moves(self):
        t, _ = read("A ball rolls toward a wall.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [1.0, 0.0, 0.0])
        t, _ = read("A ball rests on the floor near a wall.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [0.0, 0.0, 0.0])

    def test_dropped_ball_hits_block_below(self):
        t, _ = read("A ball dropped from 2 m hits a block.")
        ball, block = body(t, "ball").attrs, body(t, "block").attrs
        self.assertEqual(ball["velocity"], [0.0, 0.0, 0.0])
        self.assertEqual(ball["position"][:2], block["position"][:2])
        self.assertLess(block["position"][2], 1.0)
        self.assertEqual(simulate(t)[0]["bodies"]["ball"]["first_contact"]["with"], "block")

    def test_spelled_out_number_with_short_unit(self):
        t, unread = read("A two kg steel ball is dropped from 1 m.")
        self.assertEqual(body(t, "ball").attrs["mass"], 2.0)
        self.assertNotIn("kg", unread)

    def test_two_listed_speeds_without_respectively(self):
        t, _ = read("Two balls collide at 2 m/s and 1 m/s.")
        self.assertEqual(body(t, "ball1").attrs["velocity"], [2.0, 0.0, 0.0])
        self.assertEqual(body(t, "ball2").attrs["velocity"], [-1.0, 0.0, 0.0])

    def test_rolling_away_from_wall(self):
        t, _ = read("A ball rolls away from a wall at 2 m/s.")
        self.assertLess(body(t, "wall").attrs["position"][0], body(t, "ball").attrs["position"][0])
        o = simulate(t)[0]
        self.assertIsNone(o["bodies"]["ball"].get("first_contact"))

    def test_spring_pair_at_different_heights_spans_rest_length(self):
        t, _ = read("A ball of radius 0.3 m and a block connected by a spring at rest length 0.5 m sit on the floor.")
        a, b = body(t, "ball").attrs["position"], body(t, "block").attrs["position"]
        self.assertAlmostEqual(math.dist(a, b), 0.5, places=6)

    def test_hollow_is_unread(self):
        _, unread = read("A hollow steel ball is dropped from 1 m.")
        self.assertIn("hollow", unread)

    def test_size_before_material_noun(self):
        t, unread = read("A 10 cm stone ball is dropped from 1 m.")
        self.assertEqual(part(body(t, "ball"), "shape").attrs["radius"], 0.05)
        self.assertEqual(unread, [])

    def test_ramp_body_is_the_one_nearest_the_ramp(self):
        t, _ = read("A ball drops and a block slides down a ramp.")
        self.assertEqual(body(t, "block").attrs["position"][1], 0.0)
        self.assertEqual(body(t, "ball").attrs["position"][1], 1.5)

    def test_collision_keeps_launch_angle(self):
        t, _ = read("A ball is thrown at 10 m/s at 45 degrees toward a block.")
        v = body(t, "ball").attrs["velocity"]
        self.assertAlmostEqual(v[0], 10 / math.sqrt(2), places=4)
        self.assertAlmostEqual(v[2], 10 / math.sqrt(2), places=4)

    def test_tiny_dropped_ball_hits_tiny_block(self):
        t, _ = read("A 2 mm ball dropped from 2 m hits a 2 mm block.")
        self.assertEqual(simulate(t)[0]["bodies"]["ball"]["first_contact"]["with"], "block")

    def test_body_named_with_wall_heads_to_it(self):
        t, _ = read("A ball rolls toward a wall. A block moves at 2 m/s.")
        ball, wall = body(t, "ball").attrs, body(t, "wall").attrs
        self.assertEqual(ball["velocity"], [1.0, 0.0, 0.0])
        self.assertAlmostEqual(wall["position"][0] - ball["position"][0], 2.1, places=6)

    def test_slides_up_a_ramp(self):
        t, _ = read("A block slides up a ramp at 2 m/s.")
        v = body(t, "block").attrs["velocity"]
        self.assertLess(v[0], 0.0)
        self.assertGreater(v[2], 0.0)
        self.assertAlmostEqual(math.hypot(v[0], v[2]), 2.0, places=6)

    def test_elastic_bounce_leaves_other_bodies(self):
        t, _ = read("A ball bounces elastically on the floor. Two rubber balls collide at 2 m/s each.")
        self.assertEqual(part(body(t, "ball1"), "material").attrs["restitution"], 1.0)
        self.assertEqual(part(body(t, "ground"), "material").attrs["restitution"], 1.0)
        self.assertLess(part(body(t, "ball2"), "material").attrs["restitution"], 1.0)

    def test_listed_speeds_follow_named_order(self):
        t, _ = read("A ball and a block collide at 2 m/s and 1 m/s.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [2.0, 0.0, 0.0])
        self.assertEqual(body(t, "block").attrs["velocity"], [-1.0, 0.0, 0.0])

    def test_inelastic_bounce_applies_to_its_body(self):
        t, _ = read("A ball bounces inelastically on the floor. A cube bounces elastically on the floor.")
        self.assertEqual(part(body(t, "ball"), "material").attrs["restitution"], 0.0)
        self.assertEqual(part(body(t, "cube"), "material").attrs["restitution"], 1.0)
        t, _ = read("A ball bounces inelastically on the floor. Two rubber balls collide at 2 m/s each.")
        self.assertEqual(part(body(t, "ball1"), "material").attrs["restitution"], 0.0)
        self.assertGreater(part(body(t, "ball2"), "material").attrs["restitution"], 0.0)

    def test_collision_height_after_separation(self):
        t, _ = read("Two balls collide head-on at 2 m/s each, 1 m apart and 2 m above the floor.")
        a, b = body(t, "ball1").attrs["position"], body(t, "ball2").attrs["position"]
        self.assertAlmostEqual(a[2], 2.0)
        self.assertAlmostEqual(b[0] - a[0], 1.0 + 2 * 0.1)

    def test_spring_holds_the_body_named_with_it(self):
        t, _ = read("A ball is dropped and a block hangs from a spring.")
        j = next(n for n in t.walk() if n.kind == "joint")
        self.assertEqual(j.attrs["b"], "block")

    def test_wall_run_is_timed_by_its_mover(self):
        t, _ = read("A ball rolls toward a wall 3 m away at 1 m/s. A block moves at 5 m/s.")
        self.assertGreater(t.attrs["t_end"], 6.0)

    def test_spelled_number_with_one_letter_unit(self):
        t, _ = read("A ball is dropped from two m for one s.")
        self.assertAlmostEqual(body(t, "ball").attrs["position"][2], 2.0)
        self.assertAlmostEqual(t.attrs["t_end"], 1.0)

    def test_wall_keeps_other_bodies_on_the_mover_side(self):
        t, _ = read("A ball rolls toward a wall 0.5 m away at 1 m/s. A box rests on the floor.")
        self.assertLess(body(t, "box").attrs["position"][0], body(t, "ball").attrs["position"][0])
        o = simulate(t)[0]
        self.assertTrue(any({e["a"], e["b"]} == {"ball", "wall"} for e in o["events"]))

    def test_pendulum_holds_the_body_named_with_it(self):
        t, _ = read("A block rests on the floor. A ball hangs from a 1 m pendulum.")
        j = next(n for n in t.walk() if n.kind == "joint")
        self.assertEqual(j.attrs["b"], "ball")

    def test_impact_speed_is_not_a_launch_speed(self):
        t, x = read("A ball is dropped from 2 m and hits the floor at 6 m/s.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [0.0, 0.0, 0.0])
        self.assertIn("6 m/s", x)

    def test_collision_keeps_stated_launch_directions(self):
        t, _ = read("A ball is thrown straight up at 5 m/s and hits a block.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [0.0, 0.0, 5.0])
        self.assertLessEqual(t.attrs["t_end"], 5.0)
        t, _ = read("A ball thrown at 45 degrees at 5 m/s hits a block thrown at 30 degrees at 3 m/s.")
        v = body(t, "block").attrs["velocity"]
        self.assertAlmostEqual(v[0], -3 * math.cos(math.radians(30)))
        self.assertAlmostEqual(v[2], 1.5)

    def test_wall_toward_and_away_bodies(self):
        t, _ = read("A ball rolls toward a wall 2 m away at 1 m/s. A block rolls away from the wall at 1 m/s.")
        ball, block, wall = (body(t, k).attrs for k in ("ball", "block", "wall"))
        self.assertGreater(wall["position"][0], ball["position"][0])
        self.assertLess(block["position"][0], ball["position"][0])
        self.assertLess(block["velocity"][0], 0)
        o = simulate(t)[0]
        self.assertTrue(any({e["a"], e["b"]} == {"ball", "wall"} for e in o["events"]))

    def test_release_above_water_falls_into_it(self):
        t, _ = read("A ball is released from 2 m above water.")
        self.assertIn("surface", next(n for n in t.walk() if n.kind == "field" and n.id == "fluid").attrs)
        self.assertLess(simulate(t)[0]["bodies"]["ball"]["position"][2], 2.0)

    def test_floor_impact_is_not_a_collision_role(self):
        t, _ = read("A ball is dropped from 2 m and hits the floor. Two carts collide head-on at 2 m/s each.")
        self.assertEqual(body(t, "cart1").attrs["velocity"], [2.0, 0.0, 0.0])
        self.assertEqual(body(t, "cart2").attrs["velocity"], [-2.0, 0.0, 0.0])
        self.assertEqual(body(t, "ball").attrs["velocity"], [0.0, 0.0, 0.0])

    def test_each_speed_stops_at_later_clause(self):
        t, _ = read("Two balls move at 2 m/s each while a block moves at 1 m/s.")
        self.assertEqual(body(t, "ball2").attrs["velocity"], [2.0, 0.0, 0.0])
        self.assertEqual(body(t, "block").attrs["velocity"], [1.0, 0.0, 0.0])

    def test_launch_angle_on_a_ramp(self):
        t, _ = read("A ball is thrown at 10 m/s at an angle of 45 degrees on a ramp.")
        v = body(t, "ball").attrs["velocity"]
        self.assertGreater(v[2], 0)

    def test_elastic_wall_bounce_keeps_floor(self):
        t, _ = read("A ball is dropped from 2 m onto the floor. A cube bounces elastically off a wall.")
        self.assertEqual(part(body(t, "wall"), "material").attrs["restitution"], 1.0)
        self.assertLess(part(body(t, "ground"), "material").attrs["restitution"], 1.0)

    def test_straight_down_from_a_ramp_is_vertical(self):
        t, _ = read("A ball is thrown straight down at 3 m/s from a ramp.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [0.0, 0.0, -3.0])

    def test_spring_pair_after_collision_sentence(self):
        t, _ = read("Two balls collide head-on at 2 m/s each. A spring connects a block and a cart.")
        sp = next(n for n in t.walk() if n.id == "spring")
        self.assertEqual((sp.attrs["a"], sp.attrs["b"]), ("block", "cart"))

    def test_horizontal_spring_launch_keeps_direction(self):
        t, _ = read("A block on a horizontal spring is launched straight up at 3 m/s.")
        self.assertEqual(body(t, "block").attrs["velocity"], [0.0, 0.0, 3.0])

    def test_second_medium_is_unread_not_swapped(self):
        t, unread = read("A ball is submerged in water. A block falls through air.")
        self.assertEqual(next(n for n in t.walk() if n.id == "fluid").attrs["density"], 997.0)
        self.assertIn("air", unread)

    def test_density_of_unread_medium_is_unread(self):
        t, unread = read("A wooden ball floats in water. The air density is 1.2 kg/m3.")
        self.assertEqual(next(n for n in t.walk() if n.id == "fluid").attrs["density"], 997.0)
        self.assertIn("1.2 kg/m3", unread)

    def test_drop_onto_a_block_hits_it(self):
        t, _ = read("A ball is dropped from 2 m onto a block.")
        self.assertEqual(body(t, "block").attrs["position"][0], body(t, "ball").attrs["position"][0])
        self.assertTrue(any({e["a"], e["b"]} == {"ball", "block"} for e in simulate(t)[0]["events"]))

    def test_then_separates_speeds(self):
        t, _ = read("A ball moves at 2 m/s, then a block moves at 4 m/s.")
        self.assertEqual(body(t, "ball").attrs["velocity"][0], 2.0)
        self.assertEqual(body(t, "block").attrs["velocity"][0], 4.0)

    def test_made_of_material_stays_with_its_body(self):
        t, _ = read("A ball made of wood and a steel block collide.")
        mat = lambda n: next(c for c in body(t, n).children if c.kind == "material").attrs["name"]
        self.assertEqual((mat("ball"), mat("block")), ("wood", "steel"))

    def test_pool_of_named_liquid(self):
        t, unread = read("A ball is dropped into a pool of oil.")
        self.assertEqual(next(c for c in t.children if c.id == "fluid").attrs["medium"], "oil")
        self.assertNotIn("oil", unread)

    def test_body_acceleration_is_not_gravity(self):
        t, unread = read("In zero gravity, a cart accelerates horizontally at 2 m/s2.")
        self.assertEqual(next(c for c in t.children if c.id == "gravity").attrs["g"], [0, 0, 0])
        self.assertIn("2 m/s2", unread)

    def test_spelled_number_with_compound_unit(self):
        t, _ = read("A ball moves at two m/s.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [2.0, 0.0, 0.0])

    def test_drop_onto_block_then_height_goes_to_ball(self):
        t, _ = read("A ball drops onto a block from 2 m.")
        self.assertEqual(body(t, "ball").attrs["position"][2], 2.0)
        self.assertEqual(body(t, "block").attrs["position"][2], 0.1)

    def test_drop_onto_block_at_rest_is_vertical(self):
        t, _ = read("A ball is dropped from 2 m onto a block at rest.")
        self.assertEqual(body(t, "ball").attrs["velocity"], [0.0, 0.0, 0.0])
        self.assertEqual(body(t, "block").attrs["position"][2], 0.1)

    def test_moving_target_keeps_its_speed(self):
        t, _ = read("A ball rolls toward a block moving at 1 m/s.")
        self.assertEqual(body(t, "block").attrs["velocity"], [-1.0, 0.0, 0.0])

    def test_from_distance_away_toward_wall_hits_it(self):
        t, _ = read("A ball rolls from 5 m away toward a wall.")
        self.assertGreater(body(t, "wall").attrs["position"][0], body(t, "ball").attrs["position"][0])

    def test_plural_colliders_keep_their_pair(self):
        t, _ = read("A ball rises and two cubes collide head-on.")
        self.assertEqual(body(t, "cube1").attrs["position"][1], body(t, "cube2").attrs["position"][1])
        self.assertNotEqual(body(t, "ball").attrs["position"][1], body(t, "cube1").attrs["position"][1])

    def test_wall_and_collision_distances_are_separate(self):
        t, _ = read("Two balls 1 m apart collide head-on at 1 m/s each. A block rolls toward a wall 3 m away at 1 m/s.")
        gap = body(t, "ball2").attrs["position"][0] - body(t, "ball1").attrs["position"][0]
        self.assertAlmostEqual(gap, 1.2)
        self.assertAlmostEqual(body(t, "wall").attrs["position"][0] - body(t, "block").attrs["position"][0], 3.1)

    def test_drop_onto_stone_floor_does_not_collide_other_body(self):
        t, unread = read("A 50 g glass block is dropped from 12 m onto a stone floor. A 60 kg ball is launched at 4.5 m/s at 30 degrees.")
        self.assertEqual(unread, [])
        self.assertEqual(validate(t), [])
        self.assertEqual(body(t, "block").attrs["velocity"], [0.0, 0.0, 0.0])
        self.assertEqual(body(t, "block").attrs["position"][2], 12.0)
        self.assertLess(body(t, "ball").attrs["position"][2], 1.0)
        self.assertGreater(body(t, "ball").attrs["velocity"][0], 0.0)

    def test_two_walls_apart(self):
        t, unread = read("A rubber ball bounces between two elastic walls 2 m apart at 4 m/s.")
        self.assertEqual(unread, [])
        self.assertEqual(validate(t), [])
        w1, w2 = body(t, "wall1"), body(t, "wall2")
        self.assertEqual(part(w1, "shape").attrs["normal"], [1.0, 0.0, 0.0])
        self.assertEqual(part(w2, "shape").attrs["normal"], [-1.0, 0.0, 0.0])
        self.assertEqual(part(w1, "shape").attrs["offset"], -1.0)
        self.assertEqual(part(w2, "shape").attrs["offset"], -1.0)
        self.assertEqual(part(w1, "material").attrs["restitution"], 1.0)
        self.assertEqual(part(w2, "material").attrs["restitution"], 1.0)

    def test_engineering_materials(self):
        for word, name, rho in (("brass", "brass", 8500.0), ("copper", "copper", 8960.0),
                                ("tungsten", "tungsten", 19250.0), ("titanium", "titanium", 4500.0),
                                ("sandy", "sand", 1600.0)):
            t, unread = read(f"A {word} ball is dropped from 2 m.")
            self.assertEqual(unread, [], word)
            m = part(body(t, "ball"), "material").attrs
            self.assertEqual((m["name"], m["density"]), (name, rho))


if __name__ == "__main__":
    unittest.main()
