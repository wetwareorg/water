"""TYPE 2 runtime 'flow': deliberate reasoning about the physics of a universe.

`imagine` is TYPE 1: one fast pass from words to a universe. `flow` is TYPE 2: it is
steered by a natural-language goal and searches the universe's controls by simulating
each candidate (optimal control by direct search on the engine). Every candidate is a
rewrite of the imagined tree, so the run is a derivation of universes, each with its own id.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from xml.sax.saxutils import escape, quoteattr

from .blueprint import num, render
from .mechanics import simulate
from .read import MAX_STEPS, extent, read
from .steer import Goal, steer
from .tree import Node, bodies, tree_id, validate

GRID = 9
BUDGET = 64
GOLD = (math.sqrt(5) - 1) / 2
UNITS = {"angle": "degrees", "speed": "m/s", "height": "m", "length": "m", "stiffness": "N/m", "mass": "kg",
         "range": "m", "z_max": "m", "t": "s", "period": "s"}
OBSERVABLES = {"range": "first_contact.range", "z_max": "z_max", "speed": "first_contact.speed", "t": "first_contact.t",
               "period": "period"}


@dataclass
class Think:
    control: float
    observed: float | None
    cost: float
    universe: str


@dataclass
class Flow:
    goal: Goal
    body: str
    control: str
    bounds: tuple
    start: float
    thoughts: list = field(default_factory=list)
    best: Think | None = None
    alternatives: list = field(default_factory=list)
    reached: bool | None = None
    type1: str = ""
    text: str = ""


def _joint(tree, kind, bid):
    return next((c for c in tree.children if c.kind == "joint" and c.attrs["type"] == kind and bid in (c.attrs["a"], c.attrs["b"])), None)


def _tol(target):
    """How close an observation must be to count as meeting the target: 0.1 %, or 1 µ(SI unit) for a zero target."""
    return max(1e-3 * abs(target), 1e-6)


def _ground(tree, bid):
    b = _body(tree, bid)
    sh = b.child("shape").attrs
    return b.attrs.get("static") and sh["type"] == "plane" and sh["normal"][2] > 0


def _sliding_plane(tree: Node, bid: str):
    """If body `bid` starts resting on a static upward-facing plane, return (plane, unit_normal, mu)."""
    b = _body(tree, bid)
    sh = b.child("shape")
    if sh is None:
        return None
    x0, v0 = b.attrs["position"], b.attrs["velocity"]
    bmat = b.child("material")
    bmu = bmat.attrs["friction"] if bmat else 0.0
    for p in bodies(tree):
        if not p.attrs.get("static"):
            continue
        psh_node = p.child("shape")
        if psh_node is None:
            continue
        psh = psh_node.attrs
        if psh["type"] != "plane" or psh["normal"][2] <= 0:
            continue
        n0 = psh["normal"]
        k = math.sqrt(sum(c * c for c in n0))
        n = [c / k for c in n0]
        off = psh["offset"] / k
        d = sum(a * x for a, x in zip(n, x0)) - off - extent(sh, n)
        vn = sum(a * v for a, v in zip(n, v0))
        if abs(d) <= 1e-6 and vn <= 1e-6:
            pmat = p.child("material")
            pmu = pmat.attrs["friction"] if pmat else 0.0
            return p, n, math.sqrt(bmu * pmu)
    return None


def _period_body(tree, dyn):
    """The endpoint whose period `simulate` measures: `b` of a rod or spring if it moves, else `a`."""
    ids = {b.id: b for b in dyn}
    for j in tree.children:
        if j.kind == "joint" and j.attrs["type"] in ("rod", "spring"):
            end = j.attrs["b"] if j.attrs["b"] in ids else j.attrs["a"]
            if end in ids:
                return ids[end]
    return None


def _gmag(tree):
    return sum(math.sqrt(sum(x * x for x in c.attrs["g"])) for c in tree.children if c.kind == "field" and c.attrs["type"] == "gravity")


def _body(tree, bid) -> Node:
    return next(b for b in bodies(tree) if b.id == bid)


def value(tree: Node, bid: str, control: str) -> float:
    b = _body(tree, bid)
    v = b.attrs["velocity"]
    if control == "angle":
        return math.degrees(math.atan2(v[2], math.hypot(v[0], v[1])))
    if control == "speed":
        return math.sqrt(sum(x * x for x in v))
    if control == "height":
        return b.attrs["position"][2]
    if control == "length":
        return _joint(tree, "rod", bid).attrs["length"]
    if control == "stiffness":
        return _joint(tree, "spring", bid).attrs["stiffness"]
    return b.attrs["mass"]


def _usable(tree, bid, control) -> str | None:
    b = _body(tree, bid)
    speed = math.sqrt(sum(x * x for x in b.attrs["velocity"]))
    if control == "angle" and speed == 0:
        return "it has no launch speed to aim"
    if control == "length" and not _joint(tree, "rod", bid):
        return "it hangs from no rod"
    if control == "stiffness" and not _joint(tree, "spring", bid):
        return "it is on no spring"
    return None


def rewrite(tree: Node, bid: str, control: str, x: float, words: str, impact: bool = True) -> Node:
    """One production of the derivation: the tree with `control` of body `bid` set to x."""
    t = copy.deepcopy(tree)
    b = _body(t, bid)
    why = f"steer: {words}"
    v = b.attrs["velocity"]
    if control in ("angle", "speed"):
        s = math.sqrt(sum(c * c for c in v))
        h = math.hypot(v[0], v[1])
        ux, uy = (v[0] / h, v[1] / h) if h > 0 else (1.0, 0.0)
        a = math.atan2(v[2], h) if s > 0 else 0.0
        if control == "angle":
            a = math.radians(x)
        else:
            s = x
        b.set("velocity", [s * math.cos(a) * ux, s * math.cos(a) * uy, s * math.sin(a)], why)
    elif control == "height":
        p = list(b.attrs["position"])
        p[2] = x
        b.set("position", p, why)
    elif control == "length":
        rod = _joint(t, "rod", bid)
        piv = _body(t, rod.attrs["a"] if rod.attrs["b"] == bid else rod.attrs["b"])
        d = [b.attrs["position"][k] - piv.attrs["position"][k] for k in range(3)]
        n = math.sqrt(sum(c * c for c in d)) or 1.0
        b.set("position", [piv.attrs["position"][k] + d[k] / n * x for k in range(3)], why)
        rod.set("length", x, why)
    elif control == "stiffness":
        _joint(t, "spring", bid).set("stiffness", x, why)
    else:
        b.set("mass", x, why)
    _horizon(t, bid, impact)
    return t


def _nice_floor(x):
    e = 10.0 ** math.floor(math.log10(x))
    return math.floor(x / e) * e


def _horizon(t: Node, bid: str, impact: bool = True):
    """Keep dt and t_end long enough to see what the goal asks about, after a rewrite.

    `impact`: the goal is an impact speed, so wait for the body to reach a wall or another body."""
    b = _body(t, bid)
    g = _gmag(t)
    dt, t_end = t.attrs["dt"], t.attrs["t_end"]
    need, fall = 0.0, None
    rod, spring = _joint(t, "rod", bid), _joint(t, "spring", bid)
    if rod and g > 0:
        need = 4.5 * 2 * math.pi * math.sqrt(rod.attrs["length"] / g)
    elif spring and spring.attrs["stiffness"] > 0:
        ends = [_body(t, spring.attrs[k]) for k in ("a", "b")]
        ms = [e.attrs["mass"] for e in ends if not e.attrs.get("static")]
        mu = ms[0] if len(ms) == 1 else ms[0] * ms[1] / (ms[0] + ms[1])
        w2 = spring.attrs["stiffness"] / mu - (spring.attrs["damping"] / (2 * mu)) ** 2 if mu > 0 else 0.0
        period = 2 * math.pi / math.sqrt(w2 if w2 > 0 else spring.attrs["stiffness"] / max(mu, 1e-300))
        need = 4.5 * period
        if 0 < period / 20 < dt:
            dt = _nice_floor(period / 20)
    else:
        if g > 0 and b.attrs["velocity"][2] > 0:
            need = 1.5 * b.attrs["velocity"][2] / g + 1.0
        ground = max((c.child("shape").attrs["offset"] for c in bodies(t)
                      if c.child("shape").attrs["type"] == "plane" and c.child("shape").attrs["normal"][2] > 0), default=None)
        if ground is not None:
            z = b.attrs["position"][2] - extent(b.child("shape"), (0, 0, 1)) - ground
            vz = b.attrs["velocity"][2]
            fall = max(z, 0.0)
            if g > 0:
                need = 1.5 * (vz + math.sqrt(vz * vz + 2 * g * max(z, 0.0))) / g + 1.0
            elif vz < 0:
                need = 1.5 * max(z, 0.0) / -vz + 1.0
    for c in bodies(t):
        n, off = c.child("shape").attrs.get("normal"), c.child("shape").attrs.get("offset")
        if not impact or c is b or n is None or abs(n[2]) > 0.5:
            continue
        gap = sum(a * x for a, x in zip(n, b.attrs["position"])) - off - extent(b.child("shape"), tuple(-x for x in n))
        closing = -sum(a * x for a, x in zip(n, b.attrs["velocity"]))
        if gap > 0 and closing > 0:
            need = max(need, 2 * gap / closing + 1.0)
    xb, vb = b.attrs["position"], b.attrs["velocity"]
    for c in bodies(t):
        if c is b or c.attrs.get("static") or "point" in (c.child("shape").attrs["type"], b.child("shape").attrs["type"]):
            continue
        d = [p - q for p, q in zip(c.attrs["position"], xb)]
        dist = math.sqrt(sum(x * x for x in d))
        if dist == 0:
            continue
        u = tuple(x / dist for x in d)
        gap = dist - extent(b.child("shape"), u) - extent(c.child("shape"), tuple(-x for x in u))
        closing = sum(x * (p - q) for x, p, q in zip(u, vb, c.attrs["velocity"]))
        if impact and gap > 0 and closing > 0:
            need = max(need, 2 * gap / closing + 1.0)
        size = min(extent(b.child("shape"), u), extent(c.child("shape"), u))
        rel = math.sqrt(sum((p - q) ** 2 for p, q in zip(vb, c.attrs["velocity"])))
        if rel > 0 and 0 < size / rel < dt:
            dt = _nice_floor(size / rel)
    sp = _sliding_plane(t, bid)
    sh_node = b.child("shape")
    assert sh_node is not None
    sh = sh_node.attrs
    if sp and g > 0:
        _, pn, mu = sp
        v0 = b.attrs["velocity"]
        vn = sum(a * v for a, v in zip(pn, v0))
        vt = math.sqrt(max(0.0, sum(c * c for c in v0) - vn * vn))
        if vt > 0 and mu > 0 and sh["type"] != "sphere":
            sin_t = math.sqrt(max(0.0, 1.0 - pn[2] * pn[2]))
            a_f = mu * g * pn[2] - g * sin_t
            if a_f > 1e-6:
                need = max(need, 1.2 * vt / a_f + 0.5)
    for fl in (c for c in t.children if c.kind == "field" and c.attrs["type"] == "fluid"):
        if sh["type"] == "sphere":
            r, area, cd = sh["radius"], math.pi * sh["radius"] ** 2, 0.47
        elif sh["type"] == "box":
            r, area, cd = (3 * math.prod(sh["size"]) / (4 * math.pi)) ** (1 / 3), sh["size"][0] * sh["size"][1], 1.05
        else:
            continue
        speed = math.sqrt(sum(c * c for c in b.attrs["velocity"]))
        drag = 6 * math.pi * fl.attrs["viscosity"] * r + 0.5 * fl.attrs["density"] * cd * area * speed
        scale = b.attrs["mass"] / drag / 2 if drag > 0 else math.inf
        if 0 < scale < dt:
            dt = _nice_floor(scale)
        vol = 4 / 3 * math.pi * r ** 3 if sh["type"] == "sphere" else math.prod(sh["size"])
        sink = b.attrs["mass"] * g - fl.attrs["density"] * vol * g
        lin, quad = 6 * math.pi * fl.attrs["viscosity"] * r, 0.5 * fl.attrs["density"] * cd * area
        if fall and sink > 0 and lin + quad > 0:
            vt = (math.sqrt(lin * lin + 4 * quad * sink) - lin) / (2 * quad) if quad > 0 else sink / lin
            ge = sink / b.attrs["mass"]
            u = fall * ge / vt ** 2
            need = max(need, 1.5 * vt / ge * (u + math.log(2) if u > 20 else math.acosh(math.exp(u))) + 1.0)
        if sp and lin > 0 and speed > 0:
            need = max(need, min(60.0, 8.0 * b.attrs["mass"] / lin + 1.0))
    if "dt" in t.read:
        dt = t.attrs["dt"]
    t_end = min(max(t_end, round(need, 1)), MAX_STEPS * dt)
    if dt != t.attrs["dt"] and "dt" not in t.read:
        t.set("dt", dt)
    if t_end != t.attrs["t_end"] and "t_end" not in t.read:
        t.set("t_end", t_end)


def observe(tree: Node, bid: str, observable: str):
    if validate(tree):
        return None, None
    try:
        obs, _ = simulate(tree)
    except ValueError:
        return None, None
    o = obs["bodies"][bid]
    if observable == "z_max":
        return o["z_max"], obs
    if observable == "period":
        mates = [j.attrs["b"] if j.attrs["a"] == bid else j.attrs["a"] for j in tree.children
                 if j.kind == "joint" and j.attrs["type"] in ("rod", "spring") and bid in (j.attrs["a"], j.attrs["b"])]
        return next((p for p in [o.get("period")] + [obs["bodies"].get(m, {}).get("period") for m in mates] if p is not None), None), obs
    fc = o.get("first_contact")
    if not fc:
        if observable == "range" and _sliding_plane(tree, bid) is not None \
                and math.sqrt(sum(c * c for c in o["velocity"])) <= 1e-3:
            return math.dist(o["position"], _body(tree, bid).attrs["position"]), obs
        return None, obs
    if observable in ("range", "t") and not _ground(tree, fc["with"]):
        return None, obs
    if observable == "range":
        return (abs(fc["range"]) if fc["range"] is not None else None), obs
    return fc[observable], obs


def _default_control(tree, bid, goal: Goal) -> str:
    if goal.observable == "period":
        order = ["length" if _joint(tree, "rod", bid) else "stiffness", "mass"]
    elif any(_body(tree, bid).attrs["velocity"]):
        order = ["angle", "speed"] if goal.mode != "target" and goal.observable in ("range", "t", "z_max") else ["speed", "angle"]
    else:
        order = ["height"]
    return next((c for c in order if c not in goal.held), order[0])


def _bounds(x0, control, goal):
    if goal.bounds:
        if control in ("speed", "length", "stiffness", "mass") and goal.bounds[0] < 0:
            raise ValueError(f"a {control} cannot be negative: bounds {goal.bounds[0]:g} to {goal.bounds[1]:g}")
        return goal.bounds
    if control == "angle":
        return (0.0, 90.0)
    if x0 > 0:
        return (x0 / 10, x0 * 10)
    return {"height": (0.1, 100.0), "speed": (0.1, 100.0)}.get(control, (0.01, 100.0))


def flow(scene: str, goal_text: str):
    """READ a scene (TYPE 1, `imagine`), then steer it toward a goal by simulated search (TYPE 2)."""
    tree, unread = read(scene)
    errs = validate(tree)
    if errs:
        raise ValueError("ill-formed tree: " + "; ".join(errs))
    dyn = [b for b in bodies(tree) if not b.attrs.get("static")]
    if not dyn:
        raise ValueError("nothing in the universe can move")
    names = {b.id for b in dyn} | {b.attrs["name"] for b in dyn}
    goal = steer(goal_text, names)
    body = next((b for b in dyn if goal.body in (b.id, b.attrs["name"])), None) \
        or (_period_body(tree, dyn) if goal.observable == "period" else None) or dyn[0]
    control = goal.control or _default_control(tree, body.id, goal)
    why = _usable(tree, body.id, control)
    if why:
        raise ValueError(f"cannot steer the {control} of {body.id}: {why}")
    x0 = value(tree, body.id, control)
    f = Flow(goal, body.id, control, _bounds(x0, control, goal), x0, type1=tree_id(tree), text=goal_text.strip())
    words = goal_text.strip()
    log = control != "angle" and f.bounds[0] > 0
    fwd = (lambda x: math.log(x)) if log else (lambda x: x)
    back = (lambda u: math.exp(u)) if log else (lambda u: u)
    trees = {}

    def cost(o):
        if o is None:
            return math.inf
        if goal.mode == "target":
            return abs(o - goal.target)
        return -o if goal.mode == "max" else o

    def ev(u):
        x = back(u)
        t = rewrite(tree, body.id, control, x, words, impact=goal.observable == "speed")
        o, obs = observe(t, body.id, goal.observable)
        th = Think(x, o, cost(o), tree_id(t))
        f.thoughts.append(th)
        trees[id(th)] = (t, obs)
        return th

    th0 = Think(x0, *(lambda o: (o, cost(o)))(observe(tree, body.id, goal.observable)[0]), tree_id(tree))
    f.thoughts.append(th0)
    trees[id(th0)] = (tree, None)
    a, b = fwd(f.bounds[0]), fwd(f.bounds[1])
    us = [a + (b - a) * i / (GRID - 1) for i in range(GRID)]
    grid = [ev(u) for u in us]
    tol_u = 1e-3 if not log else 1e-6
    tol_o = 1e-4 * max(abs(goal.target or 0.0), 1e-9)

    def golden(lo, hi, fn):
        c, d = hi - GOLD * (hi - lo), lo + GOLD * (hi - lo)
        fc, fd = fn(c), fn(d)
        while hi - lo > tol_u and len(f.thoughts) < BUDGET:
            if fc.cost <= fd.cost:
                hi, d, fd = d, c, fc
                c = hi - GOLD * (hi - lo)
                fc = fn(c)
            else:
                lo, c, fc = c, d, fd
                d = lo + GOLD * (hi - lo)
                fd = fn(d)

    roots = []
    if goal.mode == "target":
        pts = list(zip(us, grid))
        for (ua, ta), (ub, tb) in zip(pts[:GRID - 1], pts[1:GRID]):
            if (ta.observed is None) != (tb.observed is None):
                good, bad, last = (ub, ua, tb) if ta.observed is None else (ua, ub, ta)
                for _ in range(6):
                    th = ev((good + bad) / 2)
                    if th.observed is None:
                        bad = (good + bad) / 2
                    else:
                        good, last = (good + bad) / 2, th
                if last is not (tb if ta.observed is None else ta):
                    pts.append((good, last))
        if f.bounds[0] <= x0 <= f.bounds[1] and th0.observed is not None:
            pts.append((fwd(x0), th0))
        pts.sort(key=lambda p: p[0])
        h = [None if g.observed is None else g.observed - goal.target for _, g in pts]
        brackets = [(i, i + 1) for i in range(len(pts) - 1) if h[i] is not None and h[i + 1] is not None and h[i] * h[i + 1] <= 0]
        for i, j in brackets[:3]:
            lo, hi, hlo, hhi = pts[i][0], pts[j][0], h[i], h[j]
            best = pts[i][1] if abs(hlo) <= abs(hhi) else pts[j][1]
            side = 0
            while abs(best.observed - goal.target) > tol_o and hi - lo > tol_u and len(f.thoughts) < BUDGET:
                m = (lo * hhi - hi * hlo) / (hhi - hlo) if hhi != hlo else (lo + hi) / 2
                th = ev(m)
                if th.observed is None:
                    m = (lo + hi) / 2
                    th = ev(m)
                    if th.observed is None:
                        break
                hm = th.observed - goal.target
                if abs(hm) < abs(best.observed - goal.target):
                    best = th
                if hm * hhi > 0:
                    hi, hhi = m, hm
                    if side == -1:
                        hlo /= 2
                    side = -1
                elif hm * hlo > 0:
                    lo, hlo = m, hm
                    if side == 1:
                        hhi /= 2
                    side = 1
                else:
                    break
            roots.append(best)
        roots = [r for r in roots if abs(r.observed - goal.target) <= _tol(goal.target)]
        if not roots:
            k = min(range(GRID), key=lambda i: grid[i].cost)
            golden(us[max(k - 1, 0)], us[min(k + 1, GRID - 1)], ev)
    else:
        k = min(range(GRID), key=lambda i: grid[i].cost)
        golden(us[max(k - 1, 0)], us[min(k + 1, GRID - 1)], ev)

    inside = f.bounds[0] <= x0 <= f.bounds[1]
    if goal.mode == "target" and inside and th0.observed is not None \
            and abs(th0.observed - goal.target) <= _tol(goal.target):
        roots.append(th0)
    roots = list({r.control: r for r in roots}.values())
    if roots:
        roots.sort(key=lambda r: abs(fwd(r.control) - fwd(x0)) if x0 > 0 or not log else r.control)
        f.best, f.alternatives = roots[0], roots[1:]
        f.reached = True
    else:
        f.best = min(f.thoughts if inside else f.thoughts[1:], key=lambda t: t.cost)
        f.reached = None if goal.mode != "target" else math.isfinite(f.best.cost) and f.best.cost <= _tol(goal.target)
    if not math.isfinite(f.best.cost):
        raise ValueError(f"no {control} of {body.id} in {f.bounds} gives an observable {goal.observable}")
    final, obs = trees[id(f.best)]
    if obs is None:
        obs, _ = simulate(final)
    return render_flow(final, obs, unread, f), final, obs, f


def render_flow(tree: Node, obs: dict, unread: list, f: Flow) -> str:
    xml = render(tree, obs, unread)
    g = f.goal
    u = UNITS[f.control]
    head = [("runtime", "type2"), ("type1", f.type1), ("body", f.body),
            ("observe", OBSERVABLES[g.observable]), ("mode", g.mode), ("target", g.target),
            ("control", f.control), ("unit", u), ("bounds", list(f.bounds)), ("start", f.start), ("result", f.best.control),
            ("observed", f.best.observed), ("reached", f.reached), ("alternatives", [a.control for a in f.alternatives] or None),
            ("thoughts", len(f.thoughts)), ("read.target", g.words.get("target")), ("read.control", g.words.get("control")),
            ("read.bounds", g.words.get("bounds"))]
    attrs = "".join(f" {k}={quoteattr(num(v))}" for k, v in head if v is not None)
    lines = [f"  <flow{attrs}>", f"    <steer>{escape(f.text)}</steer>"]
    for i, th in enumerate(f.thoughts):
        lines.append(f"    <think i=\"{i}\" {f.control}={quoteattr(num(th.control))} observed={quoteattr(num(th.observed) if th.observed is not None else 'none')} universe={quoteattr(th.universe)}/>")
    lines.append(f"    <unread>{escape(' '.join(g.unread))}</unread>")
    lines.append("  </flow>")
    body = "\n".join(lines) + "\n"
    return xml.replace("</universe>\n", body + "</universe>\n")

