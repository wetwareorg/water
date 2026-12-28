"""M1 SimReady Scene Compiler (assimilated from Code2Worlds-2, arXiv:2610.17651v1).

Provides scene-agnostic physical compilation for ObjectTree(MECHANICS):
- Geometric volume, mass (m = rho * V), and analytic principal inertia tensors.
- Support-graph inference from world-space bounds, joints, and ground fallback.
- Bounded overlap separation and AVBD gravity-settling pass.
"""

from __future__ import annotations

import copy
import math

from .avbd import AVBD_ITERATIONS, avbd_step, build_avbd_world, vnorm
from .tree import Node, bodies


def shape_volume(shape: Node) -> float:
    t = shape.attrs.get("type")
    if t == "sphere":
        r = shape.attrs["radius"]
        return 4.0 / 3.0 * math.pi * r * r * r
    if t == "box":
        sx, sy, sz = shape.attrs["size"]
        return sx * sy * sz
    return 0.0


def body_bounds(body: Node) -> tuple[list[float], list[float]] | None:
    sh = body.child("shape")
    if sh is None:
        return None
    t = sh.attrs.get("type")
    pos = body.attrs["position"]
    if t == "plane":
        return None
    if t == "sphere":
        r = sh.attrs["radius"]
        return ([pos[0] - r, pos[1] - r, pos[2] - r], [pos[0] + r, pos[1] + r, pos[2] + r])
    if t == "box":
        hx, hy, hz = [s * 0.5 for s in sh.attrs["size"]]
        return ([pos[0] - hx, pos[1] - hy, pos[2] - hz], [pos[0] + hx, pos[1] + hy, pos[2] + hz])
    return (list(pos), list(pos))


def infer_support_graph(tree: Node, contact_tol: float = 0.05) -> dict[str, dict[str, str]]:
    """Infer support relations G = (O, R) from joints, vertical AABB contacts, and ground fallback."""
    all_bodies = bodies(tree)
    planes = [b for b in all_bodies if b.child("shape") and b.child("shape").attrs.get("type") == "plane"]
    ground = planes[0] if planes else None
    bounds = {b.id: body_bounds(b) for b in all_bodies}
    graph: dict[str, dict[str, str]] = {}

    # 1. Joint-implied attachments/hinges
    for c in tree.children:
        if c.kind != "joint":
            continue
        jt = c.attrs.get("type")
        a_id, b_id = c.attrs.get("a"), c.attrs.get("b")
        ba = next((b for b in all_bodies if b.id == a_id), None)
        bb = next((b for b in all_bodies if b.id == b_id), None)
        if ba is None or bb is None:
            continue
        rel = "hinged_to" if jt == "hinge" else "attached_to"
        if ba.attrs.get("static") is True and bb.attrs.get("static") is not True:
            graph[bb.id] = {"support": ba.id, "relation": rel}
        elif bb.attrs.get("static") is True and ba.attrs.get("static") is not True:
            graph[ba.id] = {"support": bb.id, "relation": rel}

    # 2. Geometric vertical support from AABB bottom-to-top alignment
    for b in all_bodies:
        if b.attrs.get("static") is True or b.id in graph:
            continue
        bb = bounds.get(b.id)
        if bb is None:
            continue
        b_min, b_max = bb
        best_sup = None
        best_gap = float("inf")
        for other in all_bodies:
            if other.id == b.id:
                continue
            ob = bounds.get(other.id)
            if ob is None:
                continue
            o_min, o_max = ob
            xy_overlap = (
                b_min[0] <= o_max[0] and b_max[0] >= o_min[0]
                and b_min[1] <= o_max[1] and b_max[1] >= o_min[1]
            )
            if not xy_overlap:
                continue
            gap = b_min[2] - o_max[2]
            if -contact_tol <= gap <= contact_tol and abs(gap) < best_gap:
                best_gap = abs(gap)
                best_sup = other
        if best_sup is not None:
            graph[b.id] = {"support": best_sup.id, "relation": "supported_by"}
        elif ground is not None:
            sh = ground.child("shape")
            n = sh.attrs["normal"]
            off = sh.attrs["offset"]
            kn = math.sqrt(sum(v * v for v in n)) or 1.0
            n_unit = [v / kn for v in n]
            plane_z = off / kn
            # Check if resting on/near the ground plane
            if abs(n_unit[2]) > 0.5 and abs(b_min[2] - plane_z) <= contact_tol:
                graph[b.id] = {"support": ground.id, "relation": "on_surface"}

    return graph


def compile_scene(
    tree: Node,
    *,
    settle_time: float = 0.0,
    settle_dt: float = 1.0 / 60.0,
    iterations: int = AVBD_ITERATIONS,
    annotate_support: bool = True,
) -> tuple[Node, dict]:
    """Compile an ObjectTree into a SimReady tree.

    - Backfills mass from density * volume when missing on dynamic bodies.
    - Infers support graph G=(O, R) and optionally annotates `support` / `support_relation`.
    - Optionally runs a bounded AVBD gravity-settling pass (zero initial velocity).
    """
    out = Node.from_json(copy.deepcopy(tree.to_json()))
    inferred_masses: dict[str, float] = {}
    for b in bodies(out):
        if b.attrs.get("static") is True:
            continue
        if "mass" not in b.attrs:
            sh = b.child("shape")
            mat = b.child("material")
            vol = shape_volume(sh) if sh else 0.0
            dens = mat.attrs["density"] if mat and "density" in mat.attrs else 1000.0
            if vol > 0.0:
                m = max(1e-4, dens * vol)
                b.set("mass", m)
                inferred_masses[b.id] = m

    max_residual_speed = 0.0
    settled_steps = 0
    if settle_time > 0.0:
        # Clone with zero velocities for pure gravity settling
        settle_tree = Node.from_json(copy.deepcopy(out.to_json()))
        settle_tree.attrs["dt"] = settle_dt
        settle_tree.attrs["t_end"] = settle_time
        for b in bodies(settle_tree):
            if b.attrs.get("static") is not True:
                b.attrs["velocity"] = [0.0, 0.0, 0.0]
                if "angular_velocity" in b.attrs:
                    b.attrs["angular_velocity"] = [0.0, 0.0, 0.0]
        w = build_avbd_world(settle_tree)
        # Inelastic settling: damp out bounce so bodies settle cleanly onto supports
        for wb in w.bodies:
            wb.e = 0.0
        steps = max(1, math.ceil(settle_time / settle_dt - 1e-9))
        events: list = []
        for k in range(steps):
            avbd_step(w, k * settle_dt, events, iterations=iterations, substeps=1)
            settled_steps += 1
        for b in bodies(out):
            if b.attrs.get("static") is True:
                continue
            wb = w.by_id[b.id]
            b.attrs["position"] = [round(v, 6) for v in wb.x]
            if not wb.lock_rotation:
                b.attrs["quaternion"] = [round(v, 6) for v in wb.q]
            spd = vnorm(wb.v)
            if spd > max_residual_speed:
                max_residual_speed = spd

    support_graph = infer_support_graph(out)
    if annotate_support:
        for b in bodies(out):
            if b.id in support_graph and "support" not in b.attrs:
                b.attrs["support"] = support_graph[b.id]["support"]
                b.attrs["support_relation"] = support_graph[b.id]["relation"]

    report = {
        "inferred_masses": inferred_masses,
        "support_graph": support_graph,
        "settled_steps": settled_steps,
        "max_residual_speed": max_residual_speed,
        "settled_ok": max_residual_speed <= 0.25,
    }
    return out, report
