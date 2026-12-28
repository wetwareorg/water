"""MECHANICS: integrate an ObjectTree(MECHANICS) and observe what happens.

Translational rigid bodies (no rotation), velocity Verlet with a predicted
velocity for velocity-dependent forces, then rod projection and contacts.
Spheres touch planes without friction (rolling is not modelled).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .read import extent
from .tree import Node

CD = {"sphere": 0.47, "box": 1.05}
EVENTS_PER_PAIR = 8


def add(a, b):
    return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]


def sub(a, b):
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]


def mul(a, s):
    return [a[0] * s, a[1] * s, a[2] * s]


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def norm(a):
    return math.sqrt(dot(a, a))


@dataclass
class Body:
    node: Node
    x: list
    v: list
    m: float
    w: float  # inverse mass
    shape: Node
    e: float
    mu: float
    vol: float
    plane: tuple | None = None  # (n, offset) for static planes

    @property
    def id(self):
        return self.node.id

    def ext(self, n):
        return extent(self.shape, n)


@dataclass
class World:
    bodies: list
    g: list
    fluids: list
    springs: list
    rods: list
    dt: float
    t_end: float
    by_id: dict = field(default_factory=dict)


def world(tree: Node) -> World:
    g = [0.0, 0.0, 0.0]
    fluids, springs, rods, bodies = [], [], [], []
    for c in tree.children:
        a = c.attrs
        if c.kind == "field" and a["type"] == "gravity":
            g = add(g, a["g"])
        elif c.kind == "field" and a["type"] == "fluid":
            fluids.append(a)
        elif c.kind == "joint" and a["type"] == "spring":
            springs.append(a)
        elif c.kind == "joint" and a["type"] == "rod":
            rods.append(a)
        elif c.kind == "body":
            sh = c.child("shape")
            mat = c.child("material")
            e, mu = (mat.attrs["restitution"], mat.attrs["friction"]) if mat else (1.0, 0.0)
            t = sh.attrs["type"]
            vol = 4 / 3 * math.pi * sh.attrs["radius"] ** 3 if t == "sphere" else (math.prod(sh.attrs["size"]) if t == "box" else 0.0)
            static = a.get("static") is True
            plane = None
            if t == "plane":
                n = sh.attrs["normal"]
                k = norm(n)
                plane = (mul(n, 1 / k), sh.attrs["offset"] / k)
            m = 0.0 if static else a["mass"]
            bodies.append(Body(c, list(a["position"]), list(a["velocity"]), m, 0.0 if static else 1 / m, sh, e, mu, vol, plane))
    w = World(bodies, g, fluids, springs, rods, tree.attrs["dt"], tree.attrs["t_end"])
    w.by_id = {b.id: b for b in bodies}
    return w


def submerged(b: Body, fl) -> float:
    """Submerged volume of b in fluid fl (surface is a horizontal plane z = surface)."""
    if b.vol == 0.0:
        return 0.0
    if "surface" not in fl:
        return b.vol
    s = fl["surface"]
    t = b.shape.attrs["type"]
    if t == "sphere":
        r = b.shape.attrs["radius"]
        h = min(max(s - (b.x[2] - r), 0.0), 2 * r)
        return math.pi * h * h * (3 * r - h) / 3
    sx, sy, sz = b.shape.attrs["size"]
    h = min(max(s - (b.x[2] - sz / 2), 0.0), sz)
    return sx * sy * h


def applied(w: World, xs, vs):
    """Forces on every dynamic body except contact forces."""
    F = []
    for i, b in enumerate(w.bodies):
        if b.w == 0.0:
            F.append([0.0, 0.0, 0.0])
            continue
        f = mul(w.g, b.m)
        saved = b.x
        b.x = xs[i]
        v = vs[i]
        for fl in w.fluids:
            vsub = submerged(b, fl)
            if vsub == 0.0:
                continue
            frac = vsub / b.vol
            f = add(f, mul(w.g, -fl["density"] * vsub))
            speed = norm(v)
            if speed > 0:
                t = b.shape.attrs["type"]
                if t == "sphere":
                    r = b.shape.attrs["radius"]
                    area = math.pi * r * r
                else:
                    sx, sy, sz = b.shape.attrs["size"]
                    area = (abs(v[0]) * sy * sz + abs(v[1]) * sx * sz + abs(v[2]) * sx * sy) / speed
                    r = (3 * b.vol / (4 * math.pi)) ** (1 / 3)
                quad = 0.5 * fl["density"] * CD[t] * area * speed
                stokes = 6 * math.pi * fl["viscosity"] * r
                f = add(f, mul(v, -frac * (quad + stokes)))
        b.x = saved
        F.append(f)
    for sp in w.springs:
        ia, ib = _idx(w, sp["a"]), _idx(w, sp["b"])
        d = sub(xs[ib], xs[ia])
        dist = norm(d)
        n = mul(d, 1 / dist) if dist > 0 else [1.0, 0.0, 0.0]
        rel = dot(sub(vs[ib], vs[ia]), n)
        mag = sp["stiffness"] * (dist - sp["rest_length"]) + sp["damping"] * rel
        F[ia] = add(F[ia], mul(n, mag))
        F[ib] = add(F[ib], mul(n, -mag))
    return F


def _idx(w, bid):
    return next(i for i, b in enumerate(w.bodies) if b.id == bid)


def contact_forces(w: World, xs, vs, F):
    """Normal support and Coulomb friction from static planes on resting bodies."""
    kinetic = []
    for i, b in enumerate(w.bodies):
        if b.w == 0.0:
            continue
        for p in w.bodies:
            if p.plane is None:
                continue
            n, off = p.plane
            b.x, saved = xs[i], b.x
            d = dot(n, xs[i]) - off - b.ext(n)
            b.x = saved
            vn = dot(vs[i], n)
            fn = -dot(F[i], n)
            if d > 1e-9 or fn <= 0 or vn > 1e-6:
                continue
            F[i] = add(F[i], mul(n, fn))
            mu = math.sqrt(b.mu * p.mu)
            if mu == 0 or b.shape.attrs["type"] == "sphere":
                continue
            vt = sub(vs[i], mul(n, vn))
            st = norm(vt)
            if st > 1e-6:
                F[i] = add(F[i], mul(vt, -mu * fn / st))
                kinetic.append((i, n, vt))
            else:
                ft = sub(F[i], mul(n, dot(F[i], n)))
                mt = norm(ft)
                if mt <= mu * fn:
                    F[i] = sub(F[i], ft)
                elif mt > 0:
                    F[i] = add(F[i], mul(ft, -mu * fn / mt))
    return F, kinetic


def accel(w, xs, vs):
    F, kinetic = contact_forces(w, xs, vs, applied(w, xs, vs))
    return [mul(F[i], b.w) for i, b in enumerate(w.bodies)], kinetic


def energy(w: World) -> float:
    e = 0.0
    for b in w.bodies:
        if b.w:
            e += 0.5 * b.m * dot(b.v, b.v) - b.m * dot(w.g, b.x)
    for sp in w.springs:
        d = norm(sub(w.by_id[sp["b"]].x, w.by_id[sp["a"]].x)) - sp["rest_length"]
        e += 0.5 * sp["stiffness"] * d * d
    return e


def step(w: World, t: float, events: list):
    dt = w.dt
    xs = [b.x for b in w.bodies]
    vs = [b.v for b in w.bodies]
    a0, _ = accel(w, xs, vs)
    x1 = [add(add(xs[i], mul(vs[i], dt)), mul(a0[i], 0.5 * dt * dt)) for i in range(len(xs))]
    vp = [add(vs[i], mul(a0[i], dt)) for i in range(len(xs))]
    a1, kinetic = accel(w, x1, vp)
    v1 = [add(vs[i], mul(add(a0[i], a1[i]), 0.5 * dt)) for i in range(len(xs))]
    for i, n, vt in kinetic:
        vt1 = sub(v1[i], mul(n, dot(v1[i], n)))
        if dot(vt1, vt) < 0:
            v1[i] = sub(v1[i], vt1)
            vt0 = sub(vs[i], mul(n, dot(vs[i], n)))
            at0 = norm(sub(a0[i], mul(n, dot(a0[i], n))))
            dx = sub(x1[i], xs[i])
            ts = min(dt, norm(vt0) / at0) if at0 else dt
            x1[i] = add(sub(x1[i], sub(dx, mul(n, dot(dx, n)))), mul(vt0, ts / 2))
    for i, b in enumerate(w.bodies):
        if b.w:
            b.x, b.v = x1[i], v1[i]
    for _ in range(4):
        for rod in w.rods:
            _rod(w.by_id[rod["a"]], w.by_id[rod["b"]], rod["length"])
    _contacts(w, t + dt, events)


def _rod(a: Body, b: Body, length: float):
    d = sub(b.x, a.x)
    dist = norm(d)
    ws = a.w + b.w
    if dist == 0 or ws == 0:
        return
    n = mul(d, 1 / dist)
    c = dist - length
    a.x = add(a.x, mul(n, c * a.w / ws))
    b.x = sub(b.x, mul(n, c * b.w / ws))
    rel = dot(sub(b.v, a.v), n)
    a.v = add(a.v, mul(n, rel * a.w / ws))
    b.v = sub(b.v, mul(n, rel * b.w / ws))


def _event(events, t, a, b, speed):
    if sum(1 for e in events if {e["a"], e["b"]} == {a.id, b.id}) < EVENTS_PER_PAIR:
        events.append({"t": t, "a": a.id, "b": b.id, "speed": speed, "at": list(a.x)})


def _half(b):
    return [s / 2 for s in b.shape.attrs["size"]]


def _overlap(a, b):
    """(normal from a to b, penetration depth) for axis-aligned boxes and spheres, or None if apart."""
    d = sub(b.x, a.x)
    ta, tb = a.shape.attrs["type"], b.shape.attrs["type"]
    if ta == "sphere" and tb == "sphere":
        dist = norm(d)
        depth = a.shape.attrs["radius"] + b.shape.attrs["radius"] - dist
        return (mul(d, 1 / dist) if dist > 0 else [1.0, 0.0, 0.0], depth) if depth > 0 else None
    if ta == "box" and tb == "box":
        ha, hb = _half(a), _half(b)
        depths = [ha[k] + hb[k] - abs(d[k]) for k in range(3)]
        k = min(range(3), key=lambda k: depths[k])
        if depths[k] <= 0:
            return None
        n = [0.0, 0.0, 0.0]
        n[k] = 1.0 if d[k] >= 0 else -1.0
        return n, depths[k]
    if ta == "sphere":
        n, depth = _overlap(b, a) or (None, 0)
        return (mul(n, -1), depth) if n else None
    h, r = _half(a), b.shape.attrs["radius"]
    q = [max(-h[k], min(h[k], d[k])) for k in range(3)]
    gap = sub(d, q)
    dist = norm(gap)
    if dist > 0:
        return (mul(gap, 1 / dist), r - dist) if dist < r else None
    k = min(range(3), key=lambda k: h[k] - abs(d[k]))
    n = [0.0, 0.0, 0.0]
    n[k] = 1.0 if d[k] >= 0 else -1.0
    return n, h[k] - abs(d[k]) + r


def _contacts(w: World, t: float, events: list):
    dyn = [b for b in w.bodies if b.w]
    for b in dyn:
        for p in w.bodies:
            if p.plane is None:
                continue
            n, off = p.plane
            d = dot(n, b.x) - off - b.ext(n)
            if d >= 0:
                continue
            b.x = sub(b.x, mul(n, d))
            vn = dot(b.v, n)
            if vn >= 0:
                continue
            if -vn <= 2 * max(0.0, -dot(w.g, n)) * w.dt + 1e-9:
                b.v = sub(b.v, mul(n, vn))
            else:
                e = math.sqrt(b.e * p.e)
                b.v = sub(b.v, mul(n, (1 + e) * vn))
                _event(events, t, b, p, -vn)
    for i, a in enumerate(dyn):
        for b in dyn[i + 1:]:
            if a.shape.attrs["type"] == "point" or b.shape.attrs["type"] == "point":
                continue
            hit = _overlap(a, b)
            if hit is None:
                continue
            n, overlap = hit
            ws = a.w + b.w
            a.x = sub(a.x, mul(n, overlap * a.w / ws))
            b.x = add(b.x, mul(n, overlap * b.w / ws))
            rel = dot(sub(b.v, a.v), n)
            if rel >= 0:
                continue
            e = math.sqrt(a.e * b.e)
            j = -(1 + e) * rel / ws
            a.v = sub(a.v, mul(n, j * a.w))
            b.v = add(b.v, mul(n, j * b.w))
            _event(events, t, a, b, -rel)


def _along(b, axis):
    if isinstance(axis, Body):
        r = sub(b.x, axis.x)
        return r[2] * b.v[0] - r[0] * b.v[2]
    direction, other = axis
    return dot(sub(b.v, other.v), direction)


def _needs_avbd(tree: Node) -> bool:
    if tree.attrs.get("integrator") == "avbd":
        return True
    if tree.attrs.get("integrator") == "velocity-verlet":
        return False
    for c in tree.children:
        if c.kind == "joint" and c.attrs.get("type") in ("spherical", "fixed", "hinge", "slide"):
            return True
        if c.kind == "body" and any(k in c.attrs for k in ("quaternion", "angular_velocity", "collision_group", "collision_mask")):
            return True
    return False


def simulate(tree: Node, trace_every: int = 0):
    """Run the universe to t_end; return (observations, samples)."""
    if _needs_avbd(tree):
        from .avbd import simulate_avbd
        return simulate_avbd(tree, trace_every=trace_every)
    w = world(tree)
    dt = w.dt
    steps = max(1, math.ceil(w.t_end / dt - 1e-9))
    dyn = [b for b in w.bodies if b.w]
    track = {b.id: {"z_max": b.x[2], "t_z_max": 0.0, "x0": list(b.x)} for b in dyn}
    axes = {}
    for j in w.rods + w.springs:
        end = w.by_id[j["b"]] if w.by_id[j["b"]].w else w.by_id[j["a"]]
        other = w.by_id[j["a"]] if end is w.by_id[j["b"]] else w.by_id[j["b"]]
        if j in w.rods:
            axis = other  # swing: count reversals of angular velocity about the pivot
        else:
            d = sub(end.x, other.x)
            axis = (mul(d, 1 / norm(d)) if norm(d) else [1.0, 0.0, 0.0], other)  # stretch rate along the spring
        axes[end.id] = (axis, _along(end, axis), [])
    events: list = []
    samples = []
    e0 = energy(w)
    t = 0.0
    for k in range(steps):
        w.dt = min(dt, w.t_end - k * dt)
        step(w, t, events)
        t = k * dt + w.dt
        if not all(math.isfinite(c) for b in dyn for c in b.x + b.v):
            raise ValueError(f"simulation diverged at t={t:g} s; dt={w.dt:g} s is too large")
        for b in dyn:
            tr = track[b.id]
            if b.x[2] > tr["z_max"]:
                tr["z_max"], tr["t_z_max"] = b.x[2], t
            if b.id in axes:
                axis, prev, cross = axes[b.id]
                cur = _along(b, axis)
                if prev > 0 >= cur:
                    cross.append(t)
                axes[b.id] = (axis, cur, cross)
        if trace_every and (k + 1) % trace_every == 0:
            samples.append((t, [(b.id, list(b.x), list(b.v)) for b in dyn]))
    w.dt = dt
    obs = {"steps": steps, "energy": {"start": e0, "end": energy(w)}, "events": events, "bodies": {}}
    for b in dyn:
        tr = track[b.id]
        o = {"position": b.x, "velocity": b.v, "z_max": tr["z_max"], "t_z_max": tr["t_z_max"]}
        first = next((e for e in events if b.id in (e["a"], e["b"])), None)
        if first:
            o["first_contact"] = {"t": first["t"], "with": first["b"] if first["a"] == b.id else first["a"], "speed": first["speed"],
                                  "range": first["at"][0] - tr["x0"][0] if first["a"] == b.id else None}
        if b.id in axes:
            cross = axes[b.id][2]
            if len(cross) >= 2:
                o["period"] = (cross[-1] - cross[0]) / (len(cross) - 1)
        for fl in w.fluids:
            o["submerged"] = submerged(b, fl) / b.vol if b.vol else 0.0
        obs["bodies"][b.id] = o
    return obs, samples
