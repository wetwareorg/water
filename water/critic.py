"""M2 Simulator Critic (assimilated from Code2Worlds-2, arXiv:2610.17651v1).

Computes 7 physical-plausibility signals from a simulated ObjectTree and its
observations, returning a structured verdict and actionable repair diagnostics
for simulator-in-the-loop refinement.
"""

from __future__ import annotations

import math

from .avbd import build_avbd_world, detect_contacts, vnorm, vsub
from .tree import Node, bodies


def critique(
    tree: Node,
    obs: dict,
    *,
    expect_motion: bool = False,
    max_penetration: float = 0.05,
    max_settle_speed: float = 0.5,
    max_peak_force: float = 1e6,
    max_tilt_rad: float = math.pi / 2.0,
    min_displacement: float = 1e-3,
    ground_margin: float = 0.1,
) -> dict:
    """Evaluate 7 physics plausibility signals and return structured critic verdict."""
    avbd_diag = obs.get("avbd") or {}
    body_obs = obs.get("bodies") or {}
    all_bodies = bodies(tree)
    dyn_bodies = [b for b in all_bodies if b.attrs.get("static") is not True]

    # 1. Penetration depth & 2. Collision pairs
    pen = float(avbd_diag.get("max_penetration", 0.0))
    pairs = list(avbd_diag.get("contact_pairs", []))
    if not avbd_diag:
        # Compute end-state overlap directly when Velocity Verlet ran
        w = build_avbd_world(tree)
        for b in dyn_bodies:
            if b.id in body_obs:
                w.by_id[b.id].x = list(body_obs[b.id]["position"])
        contacts = detect_contacts(w)
        pen = max((c.depth for c in contacts), default=0.0)
        pairs = sorted([list(p) for p in w.contact_pairs])

    # 3. Settle stability (final residual speeds)
    final_speeds: dict[str, float] = {}
    for b in dyn_bodies:
        bo = body_obs.get(b.id)
        if bo and "velocity" in bo:
            final_speeds[b.id] = vnorm(bo["velocity"])
    max_final_speed = max(final_speeds.values(), default=0.0)

    # 4. Peak contact force
    peak_force = float(avbd_diag.get("peak_contact_force", 0.0))

    # 5. Support at rest (check no dynamic body fell far below static ground plane)
    ground_z = None
    for b in all_bodies:
        sh = b.child("shape")
        if sh and sh.attrs.get("type") == "plane":
            n = sh.attrs["normal"]
            kn = math.sqrt(sum(v * v for v in n)) or 1.0
            if abs(n[2] / kn) > 0.5:
                ground_z = sh.attrs["offset"] / kn
                break
    support_violations: list[str] = []
    for b in dyn_bodies:
        bo = body_obs.get(b.id)
        if bo and ground_z is not None:
            if bo["position"][2] < ground_z - ground_margin:
                support_violations.append(b.id)

    # 6. Joint residuals & uprightness tilt
    tilt_angles: dict[str, float] = dict(avbd_diag.get("tilt_angles", {}))
    joint_violations: list[dict] = []
    for c in tree.children:
        if c.kind != "joint":
            continue
        jt = c.attrs.get("type")
        if jt == "rod":
            a_id, b_id = c.attrs["a"], c.attrs["b"]
            pa = body_obs[a_id]["position"] if a_id in body_obs else next(b.attrs["position"] for b in all_bodies if b.id == a_id)
            pb = body_obs[b_id]["position"] if b_id in body_obs else next(b.attrs["position"] for b in all_bodies if b.id == b_id)
            err = abs(vnorm(vsub(pb, pa)) - c.attrs["length"])
            if err > max_penetration:
                joint_violations.append({"joint": c.id, "error": err})

    # 7. Interaction displacement
    displacements: dict[str, float] = {}
    for b in dyn_bodies:
        bo = body_obs.get(b.id)
        if bo:
            if "displacement" in bo:
                displacements[b.id] = float(bo["displacement"])
            else:
                displacements[b.id] = vnorm(vsub(bo["position"], b.attrs["position"]))
    max_displacement = max(displacements.values(), default=0.0)

    # Assemble structured failure diagnostics
    failures: list[dict] = []
    if pen > max_penetration:
        failures.append({
            "code": "penetration",
            "value": pen,
            "message": f"max penetration {pen:.4f} m exceeds {max_penetration:.4f} m",
            "suggestion": "separate overlapping bodies or raise initial height above support",
        })
    if peak_force > max_peak_force:
        failures.append({
            "code": "explosive_contact",
            "value": peak_force,
            "message": f"peak contact force {peak_force:.1f} N exceeds {max_peak_force:.1f} N",
            "suggestion": "reduce initial overlap, velocity, or stiffness",
        })
    for bid in support_violations:
        failures.append({
            "code": "support_violation",
            "body": bid,
            "message": f"body {bid} fell below ground plane",
            "suggestion": "place body above the support surface with non-overlapping clearance",
        })
    for jv in joint_violations:
        failures.append({
            "code": "joint_violation",
            "joint": jv["joint"],
            "value": jv["error"],
            "message": f"joint {jv['joint']} residual {jv['error']:.4f} m exceeds limit",
            "suggestion": "initialize jointed bodies consistent with rest length / anchors",
        })
    for bid, ang in tilt_angles.items():
        if ang > max_tilt_rad:
            failures.append({
                "code": "excessive_tilt",
                "body": bid,
                "value": ang,
                "message": f"body {bid} tilted {math.degrees(ang):.1f} deg",
                "suggestion": "widen base, lower center of mass, or stabilize support",
            })
    if expect_motion and dyn_bodies and max_displacement < min_displacement:
        failures.append({
            "code": "no_motion",
            "value": max_displacement,
            "message": f"max displacement {max_displacement:.5f} m indicates a stagnant scene",
            "suggestion": "add initial velocity, drop height, or external force",
        })

    # Score in [0, 1]
    score = max(0.0, 1.0 - 0.25 * len(failures))
    return {
        "ok": len(failures) == 0,
        "score": score,
        "signals": {
            "penetration_depth": pen,
            "collision_pairs": pairs,
            "settle_stability": {"max_final_speed": max_final_speed, "speeds": final_speeds, "stable": max_final_speed <= max_settle_speed},
            "peak_contact_force": peak_force,
            "support_at_rest": {"ok": len(support_violations) == 0, "violations": support_violations},
            "joint_and_uprightness": {"joint_violations": joint_violations, "tilt_angles": tilt_angles},
            "interaction_displacement": {"max_displacement": max_displacement, "displacements": displacements},
        },
        "failures": failures,
    }
