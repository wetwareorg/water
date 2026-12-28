"""AVBD: Augmented Vertex Block Descent 6-DOF rigid-body solver for ObjectTree(MECHANICS).

Assimilated from jure/webphysics (AVBD, SIGGRAPH 2025) as a deterministic,
pure-Python CPU solver supporting 6-DOF rotation/inertia, box/sphere/plane
contact manifolds, Coulomb friction, collision group/mask filtering, and
unified joints (rod, spherical, fixed, hinge, slide), plus gravity, fluids,
and springs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .tree import Node

# Reference AVBD hyperparameters (jure/webphysics avbdReferenceConfig.ts)
AVBD_SUBSTEPS = 1
AVBD_ITERATIONS = 10
AVBD_ALPHA = 0.95
AVBD_BETA = 10000.0
AVBD_GAMMA = 0.99
AVBD_PENALTY_FLOOR = 1.0
AVBD_PENALTY_CAP = 1e9

CD = {"sphere": 0.47, "box": 1.05}
EVENTS_PER_PAIR = 8


# ---------------------------------------------------------------------------
# 3D vector, quaternion [w, x, y, z], 3x3 and 6x6 linear algebra (pure Python)
# ---------------------------------------------------------------------------

def vadd(a, b):
    return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]


def vsub(a, b):
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]


def vmul(a, s):
    return [a[0] * s, a[1] * s, a[2] * s]


def vdot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def vcross(a, b):
    return [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]


def vnorm(a):
    return math.sqrt(vdot(a, a))


def vunit(a, fallback=(1.0, 0.0, 0.0)):
    n = vnorm(a)
    return [a[0] / n, a[1] / n, a[2] / n] if n > 1e-12 else list(fallback)


def tangent_basis(n):
    ref = [1.0, 0.0, 0.0] if abs(n[0]) < 0.8 else [0.0, 1.0, 0.0]
    t1 = vunit(vcross(n, ref))
    t2 = vcross(n, t1)
    return t1, t2


def qnorm(q):
    n = math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])
    return [q[0] / n, q[1] / n, q[2] / n, q[3] / n] if n > 1e-12 else [1.0, 0.0, 0.0, 0.0]


def qconj(q):
    return [q[0], -q[1], -q[2], -q[3]]


def qmul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return [
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    ]


def qintegrate(q, w, dt):
    dq = [0.0, w[0] * 0.5 * dt, w[1] * 0.5 * dt, w[2] * 0.5 * dt]
    qp = qmul(dq, q)
    return qnorm([q[0] + qp[0], q[1] + qp[1], q[2] + qp[2], q[3] + qp[3]])


def qrot_diff(q_cur, q_prev):
    """Small rotation vector taking q_prev to q_cur in world space."""
    dq = qmul(q_cur, qconj(q_prev))
    sign = 1.0 if dq[0] >= 0.0 else -1.0
    return [2.0 * sign * dq[1], 2.0 * sign * dq[2], 2.0 * sign * dq[3]]


def q_to_mat3(q):
    w, x, y, z = q
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]


def mat3_vec(R, v):
    return [
        R[0][0] * v[0] + R[0][1] * v[1] + R[0][2] * v[2],
        R[1][0] * v[0] + R[1][1] * v[1] + R[1][2] * v[2],
        R[2][0] * v[0] + R[2][1] * v[1] + R[2][2] * v[2],
    ]


def mat3_t_vec(R, v):
    return [
        R[0][0] * v[0] + R[1][0] * v[1] + R[2][0] * v[2],
        R[0][1] * v[0] + R[1][1] * v[1] + R[2][1] * v[2],
        R[0][2] * v[0] + R[1][2] * v[1] + R[2][2] * v[2],
    ]


def world_inertia(R, diag):
    """R * diag(I) * R^T as a 3x3 matrix."""
    out = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
    for i in range(3):
        for j in range(3):
            out[i][j] = (
                R[i][0] * diag[0] * R[j][0]
                + R[i][1] * diag[1] * R[j][1]
                + R[i][2] * diag[2] * R[j][2]
            )
    return out


def solve_6x6(H, rhs):
    """Solve H * x = rhs for 6x6 symmetric-ish H with partial pivoting."""
    n = 6
    A = [list(H[i]) + [rhs[i]] for i in range(n)]
    for i in range(n):
        A[i][i] += 1e-12
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(A[r][col]))
        if abs(A[piv][col]) < 1e-14:
            return [0.0] * n
        if piv != col:
            A[col], A[piv] = A[piv], A[col]
        inv = 1.0 / A[col][col]
        row_c = A[col]
        for r in range(col + 1, n):
            row_r = A[r]
            f = row_r[col] * inv
            if f != 0.0:
                for k in range(col + 1, n + 1):
                    row_r[k] -= f * row_c[k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        s = A[r][n]
        for k in range(r + 1, n):
            s -= A[r][k] * x[k]
        x[r] = s / A[r][r]
    return x


def _add_rank1_6(H, g, j_vec, k_stiff, force):
    """Accumulate H += k * j j^T and g += force * j."""
    for r in range(6):
        jr = j_vec[r]
        if jr == 0.0:
            continue
        g[r] += force * jr
        kj = k_stiff * jr
        Hr = H[r]
        for c in range(6):
            Hr[c] += kj * j_vec[c]


# ---------------------------------------------------------------------------
# Body, Contact, Joint, and World structures
# ---------------------------------------------------------------------------

def _body_inertia(shape: Node, m: float, lock_rot: bool) -> list[float]:
    if m <= 0.0 or lock_rot:
        return [0.0, 0.0, 0.0]
    t = shape.attrs["type"]
    if t == "sphere":
        r = shape.attrs["radius"]
        val = 0.4 * m * r * r
        return [val, val, val]
    if t == "box":
        sx, sy, sz = shape.attrs["size"]
        return [
            m * (sy * sy + sz * sz) / 12.0,
            m * (sx * sx + sz * sz) / 12.0,
            m * (sx * sx + sy * sy) / 12.0,
        ]
    # point mass: small isotropic inertia
    val = max(1e-4 * m, 1e-6)
    return [val, val, val]


@dataclass
class AVBDBody:
    node: Node
    x: list[float]
    v: list[float]
    q: list[float]
    omega: list[float]
    m: float
    inv_m: float
    I_local: list[float]
    inv_I_local: list[float]
    lock_rotation: bool
    shape: Node
    e: float
    mu: float
    vol: float
    collision_group: int
    collision_mask: int
    plane: tuple | None = None
    # Per-step scratch
    x_prev: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    q_prev: list[float] = field(default_factory=lambda: [1.0, 0.0, 0.0, 0.0])
    y_x: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    y_q: list[float] = field(default_factory=lambda: [1.0, 0.0, 0.0, 0.0])

    @property
    def id(self) -> str:
        return self.node.id

    def rot(self):
        return q_to_mat3(self.q)

    def to_world(self, local_pt):
        return vadd(self.x, mat3_vec(self.rot(), local_pt))

    def to_local(self, world_pt):
        return mat3_t_vec(self.rot(), vsub(world_pt, self.x))

    def aabb(self):
        t = self.shape.attrs["type"]
        if t == "plane":
            return ([-1e9, -1e9, -1e9], [1e9, 1e9, 1e9])
        if t == "sphere":
            r = self.shape.attrs["radius"]
            return ([self.x[k] - r for k in range(3)], [self.x[k] + r for k in range(3)])
        if t == "box":
            R = self.rot()
            hx, hy, hz = [s * 0.5 for s in self.shape.attrs["size"]]
            ex = abs(R[0][0]) * hx + abs(R[0][1]) * hy + abs(R[0][2]) * hz
            ey = abs(R[1][0]) * hx + abs(R[1][1]) * hy + abs(R[1][2]) * hz
            ez = abs(R[2][0]) * hx + abs(R[2][1]) * hy + abs(R[2][2]) * hz
            return ([self.x[0] - ex, self.x[1] - ey, self.x[2] - ez], [self.x[0] + ex, self.x[1] + ey, self.x[2] + ez])
        return (list(self.x), list(self.x))


@dataclass
class Contact:
    key: tuple
    a: AVBDBody
    b: AVBDBody
    ra_local: list[float]
    rb_local: list[float]
    n: list[float]  # from a to b (pushes b along +n, a along -n)
    t1: list[float]
    t2: list[float]
    depth: float
    mu: float
    e: float
    lam_n: float = 0.0
    lam_t1: float = 0.0
    lam_t2: float = 0.0
    k_n: float = AVBD_PENALTY_FLOOR
    k_t: float = AVBD_PENALTY_FLOOR
    impact_vn: float = 0.0
    is_new: bool = True


@dataclass
class JointConstraint:
    id: str
    jtype: str
    a: AVBDBody
    b: AVBDBody
    anchor_a: list[float]
    anchor_b: list[float]
    length: float = 0.0
    axis_a: list[float] = field(default_factory=lambda: [0.0, 0.0, 1.0])
    axis_b: list[float] = field(default_factory=lambda: [0.0, 0.0, 1.0])
    q_rel0: list[float] = field(default_factory=lambda: [1.0, 0.0, 0.0, 0.0])
    limit_low: float | None = None
    limit_high: float | None = None
    compliance: float = 0.0
    damping: float = 0.0
    lam: list[float] = field(default_factory=lambda: [0.0] * 6)
    k: list[float] = field(default_factory=lambda: [1000.0] * 6)


@dataclass
class AVBDWorld:
    bodies: list[AVBDBody]
    by_id: dict[str, AVBDBody]
    g: list[float]
    fluids: list[dict]
    springs: list[dict]
    joints: list[JointConstraint]
    dt: float
    t_end: float
    warm_contacts: dict[tuple, tuple[float, float, float, float, float]] = field(default_factory=dict)
    max_penetration: float = 0.0
    peak_contact_force: float = 0.0
    contact_pairs: set[tuple[str, str]] = field(default_factory=set)


def build_avbd_world(tree: Node) -> AVBDWorld:
    g = [0.0, 0.0, 0.0]
    fluids, springs, raw_joints, bodies = [], [], [], []
    for c in tree.children:
        a = c.attrs
        if c.kind == "field" and a["type"] == "gravity":
            g = vadd(g, a["g"])
        elif c.kind == "field" and a["type"] == "fluid":
            fluids.append(a)
        elif c.kind == "joint" and a["type"] == "spring":
            springs.append(a)
        elif c.kind == "joint":
            raw_joints.append((c.id, a))
        elif c.kind == "body":
            sh = c.child("shape")
            mat = c.child("material")
            e, mu = (mat.attrs["restitution"], mat.attrs["friction"]) if mat else (1.0, 0.0)
            t = sh.attrs["type"]
            vol = (
                4.0 / 3.0 * math.pi * sh.attrs["radius"] ** 3
                if t == "sphere"
                else (math.prod(sh.attrs["size"]) if t == "box" else 0.0)
            )
            static = a.get("static") is True
            plane = None
            if t == "plane":
                n = sh.attrs["normal"]
                kn = vnorm(n)
                plane = (vmul(n, 1.0 / kn), sh.attrs["offset"] / kn)
            m = 0.0 if static else float(a["mass"])
            inv_m = 0.0 if static else 1.0 / m
            lock_rot = bool(a.get("lock_rotation", False)) or static or t == "point"
            I_loc = _body_inertia(sh, m, lock_rot)
            inv_I_loc = [0.0 if v == 0.0 else 1.0 / v for v in I_loc]
            q = qnorm(list(a["quaternion"])) if "quaternion" in a else [1.0, 0.0, 0.0, 0.0]
            omega = list(a["angular_velocity"]) if "angular_velocity" in a else [0.0, 0.0, 0.0]
            cg = int(a.get("collision_group", 1))
            cm = int(a.get("collision_mask", 0xFFFFFFFF))
            bodies.append(
                AVBDBody(
                    node=c,
                    x=list(a["position"]),
                    v=list(a["velocity"]),
                    q=q,
                    omega=omega,
                    m=m,
                    inv_m=inv_m,
                    I_local=I_loc,
                    inv_I_local=inv_I_loc,
                    lock_rotation=lock_rot,
                    shape=sh,
                    e=e,
                    mu=mu,
                    vol=vol,
                    collision_group=cg,
                    collision_mask=cm,
                    plane=plane,
                )
            )
    by_id = {b.id: b for b in bodies}
    joints = []
    for jid, ja in raw_joints:
        ba, bb = by_id[ja["a"]], by_id[ja["b"]]
        jt = ja["type"]
        anc_a = list(ja.get("anchor_a", [0.0, 0.0, 0.0]))
        anc_b = list(ja.get("anchor_b", [0.0, 0.0, 0.0]))
        axis = vunit(ja.get("axis", [0.0, 0.0, 1.0]))
        # Store axis in each body's local frame
        axis_a = mat3_t_vec(ba.rot(), axis)
        axis_b = mat3_t_vec(bb.rot(), axis)
        q_rel0 = qmul(qconj(ba.q), bb.q)
        joints.append(
            JointConstraint(
                id=jid,
                jtype=jt,
                a=ba,
                b=bb,
                anchor_a=anc_a,
                anchor_b=anc_b,
                length=float(ja.get("length", 0.0)),
                axis_a=axis_a,
                axis_b=axis_b,
                q_rel0=q_rel0,
                limit_low=ja.get("limit_low"),
                limit_high=ja.get("limit_high"),
                compliance=float(ja.get("compliance", 0.0)),
                damping=float(ja.get("damping", 0.0)),
            )
        )
    return AVBDWorld(
        bodies=bodies,
        by_id=by_id,
        g=g,
        fluids=fluids,
        springs=springs,
        joints=joints,
        dt=float(tree.attrs["dt"]),
        t_end=float(tree.attrs["t_end"]),
    )


# ---------------------------------------------------------------------------
# Fluids & external forces
# ---------------------------------------------------------------------------

def _submerged(b: AVBDBody, fl: dict) -> float:
    if b.vol == 0.0:
        return 0.0
    if "surface" not in fl:
        return b.vol
    s = fl["surface"]
    t = b.shape.attrs["type"]
    if t == "sphere":
        r = b.shape.attrs["radius"]
        h = min(max(s - (b.x[2] - r), 0.0), 2.0 * r)
        return math.pi * h * h * (3.0 * r - h) / 3.0
    mn, mx = b.aabb()
    sz = max(mx[2] - mn[2], 1e-9)
    h = min(max(s - mn[2], 0.0), sz)
    return b.vol * (h / sz)


def _external_forces(w: AVBDWorld) -> list[list[float]]:
    F = [[0.0, 0.0, 0.0] for _ in w.bodies]
    idx = {b.id: i for i, b in enumerate(w.bodies)}
    for i, b in enumerate(w.bodies):
        if b.inv_m == 0.0:
            continue
        f = vmul(w.g, b.m)
        for fl in w.fluids:
            vsub_vol = _submerged(b, fl)
            if vsub_vol <= 0.0:
                continue
            frac = vsub_vol / b.vol
            f = vadd(f, vmul(w.g, -fl["density"] * vsub_vol))
            spd = vnorm(b.v)
            if spd > 0.0:
                t = b.shape.attrs["type"]
                if t == "sphere":
                    r = b.shape.attrs["radius"]
                    area = math.pi * r * r
                else:
                    sx, sy, sz = b.shape.attrs["size"]
                    area = (abs(b.v[0]) * sy * sz + abs(b.v[1]) * sx * sz + abs(b.v[2]) * sx * sy) / spd
                    r = (3.0 * b.vol / (4.0 * math.pi)) ** (1.0 / 3.0)
                quad = 0.5 * fl["density"] * CD.get(t, 1.0) * area * spd
                stokes = 6.0 * math.pi * fl["viscosity"] * r
                f = vadd(f, vmul(b.v, -frac * (quad + stokes)))
        F[i] = f
    for sp in w.springs:
        ia, ib = idx[sp["a"]], idx[sp["b"]]
        ba, bb = w.bodies[ia], w.bodies[ib]
        d = vsub(bb.x, ba.x)
        dist = vnorm(d)
        n = vmul(d, 1.0 / dist) if dist > 1e-12 else [1.0, 0.0, 0.0]
        rel = vdot(vsub(bb.v, ba.v), n)
        mag = sp["stiffness"] * (dist - sp["rest_length"]) + sp["damping"] * rel
        F[ia] = vadd(F[ia], vmul(n, mag))
        F[ib] = vadd(F[ib], vmul(n, -mag))
    return F


# ---------------------------------------------------------------------------
# Broad-phase & narrow-phase contact manifold generation
# ---------------------------------------------------------------------------

def _can_collide(a: AVBDBody, b: AVBDBody) -> bool:
    if a.inv_m == 0.0 and b.inv_m == 0.0:
        return False
    if a.shape.attrs["type"] == "point" or b.shape.attrs["type"] == "point":
        if a.plane is None and b.plane is None:
            return False
    return ((a.collision_group & b.collision_mask) != 0) and ((b.collision_group & a.collision_mask) != 0)


def _aabb_overlap(ab_a, ab_b) -> bool:
    return (
        ab_a[0][0] <= ab_b[1][0] and ab_a[1][0] >= ab_b[0][0]
        and ab_a[0][1] <= ab_b[1][1] and ab_a[1][1] >= ab_b[0][1]
        and ab_a[0][2] <= ab_b[1][2] and ab_a[1][2] >= ab_b[0][2]
    )


def _box_corners_local(shape: Node):
    hx, hy, hz = [s * 0.5 for s in shape.attrs["size"]]
    return [
        [sx * hx, sy * hy, sz * hz]
        for sx in (-1.0, 1.0)
        for sy in (-1.0, 1.0)
        for sz in (-1.0, 1.0)
    ]


def _manifold_body_plane(b: AVBDBody, p: AVBDBody) -> list[tuple]:
    """Return list of (feature_id, ra_local, rb_local, normal_p_to_b, depth)."""
    n, off = p.plane
    t = b.shape.attrs["type"]
    hits = []
    if t == "sphere":
        r = b.shape.attrs["radius"]
        d = vdot(n, b.x) - off - r
        if d < 0.0:
            pt_b = vsub(b.x, vmul(n, r))
            pt_p = vsub(b.x, vmul(n, r + d))
            hits.append((0, p.to_local(pt_p), b.to_local(pt_b), list(n), -d))
    elif t == "point":
        d = vdot(n, b.x) - off
        if d < 0.0:
            pt_p = vsub(b.x, vmul(n, d))
            hits.append((0, p.to_local(pt_p), [0.0, 0.0, 0.0], list(n), -d))
    elif t == "box":
        R = b.rot()
        for ci, cloc in enumerate(_box_corners_local(b.shape)):
            cw = vadd(b.x, mat3_vec(R, cloc))
            d = vdot(n, cw) - off
            if d < 0.0:
                pt_p = vsub(cw, vmul(n, d))
                hits.append((ci, p.to_local(pt_p), cloc, list(n), -d))
        if len(hits) > 4:
            hits.sort(key=lambda h: h[4], reverse=True)
            hits = hits[:4]
    return hits


def _manifold_sphere_sphere(a: AVBDBody, b: AVBDBody) -> list[tuple]:
    d = vsub(b.x, a.x)
    dist = vnorm(d)
    ra, rb = a.shape.attrs["radius"], b.shape.attrs["radius"]
    depth = ra + rb - dist
    if depth <= 0.0:
        return []
    n = vmul(d, 1.0 / dist) if dist > 1e-12 else [0.0, 0.0, 1.0]
    pa = vadd(a.x, vmul(n, ra))
    pb = vsub(b.x, vmul(n, rb))
    return [(0, a.to_local(pa), b.to_local(pb), n, depth)]


def _manifold_box_sphere(box: AVBDBody, sph: AVBDBody) -> list[tuple]:
    """Normal points from box -> sph."""
    R = box.rot()
    h = [s * 0.5 for s in box.shape.attrs["size"]]
    r = sph.shape.attrs["radius"]
    local_c = mat3_t_vec(R, vsub(sph.x, box.x))
    q = [max(-h[k], min(h[k], local_c[k])) for k in range(3)]
    gap = vsub(local_c, q)
    dist = vnorm(gap)
    if dist > 1e-12:
        if dist >= r:
            return []
        n_loc = vmul(gap, 1.0 / dist)
        depth = r - dist
    else:
        k = min(range(3), key=lambda i: h[i] - abs(local_c[i]))
        n_loc = [0.0, 0.0, 0.0]
        n_loc[k] = 1.0 if local_c[k] >= 0.0 else -1.0
        q[k] = h[k] if local_c[k] >= 0.0 else -h[k]
        depth = h[k] - abs(local_c[k]) + r
    n_world = mat3_vec(R, n_loc)
    pb_world = vsub(sph.x, vmul(n_world, r))
    return [(0, q, sph.to_local(pb_world), n_world, depth)]


def _box_support_extent(R, half, axis):
    return (
        abs(vdot([R[0][0], R[1][0], R[2][0]], axis)) * half[0]
        + abs(vdot([R[0][1], R[1][1], R[2][1]], axis)) * half[1]
        + abs(vdot([R[0][2], R[1][2], R[2][2]], axis)) * half[2]
    )


def _manifold_box_box(a: AVBDBody, b: AVBDBody) -> list[tuple]:
    """SAT over 6 face axes for oriented boxes; normal points from a -> b."""
    Ra, Rb = a.rot(), b.rot()
    ha = [s * 0.5 for s in a.shape.attrs["size"]]
    hb = [s * 0.5 for s in b.shape.attrs["size"]]
    d = vsub(b.x, a.x)
    axes_a = [[Ra[0][k], Ra[1][k], Ra[2][k]] for k in range(3)]
    axes_b = [[Rb[0][k], Rb[1][k], Rb[2][k]] for k in range(3)]
    best_depth = float("inf")
    best_axis = None
    best_from_a = True
    for idx_ax, ax in enumerate(axes_a + axes_b):
        proj = abs(vdot(d, ax))
        ea = _box_support_extent(Ra, ha, ax)
        eb = _box_support_extent(Rb, hb, ax)
        pen = ea + eb - proj
        if pen <= 0.0:
            return []
        if pen < best_depth:
            best_depth = pen
            best_axis = ax if vdot(d, ax) >= 0.0 else vmul(ax, -1.0)
            best_from_a = idx_ax < 3
    if best_axis is None:
        return []
    n = best_axis
    # Collect incident corners penetrating the reference box
    hits = []
    if best_from_a:
        for ci, cloc in enumerate(_box_corners_local(b.shape)):
            cw = vadd(b.x, mat3_vec(Rb, cloc))
            loc_in_a = mat3_t_vec(Ra, vsub(cw, a.x))
            if all(abs(loc_in_a[k]) <= ha[k] + 1e-4 for k in range(3)):
                # Penetration along n
                n_a = mat3_t_vec(Ra, n)
                pen = sum(abs(n_a[k]) * ha[k] for k in range(3)) - vdot(loc_in_a, n_a)
                if pen > 0.0:
                    pa_w = vadd(cw, vmul(n, pen))
                    hits.append((ci, a.to_local(pa_w), cloc, n, pen))
    else:
        for ci, cloc in enumerate(_box_corners_local(a.shape)):
            cw = vadd(a.x, mat3_vec(Ra, cloc))
            loc_in_b = mat3_t_vec(Rb, vsub(cw, b.x))
            if all(abs(loc_in_b[k]) <= hb[k] + 1e-4 for k in range(3)):
                n_b = mat3_t_vec(Rb, n)
                pen = sum(abs(n_b[k]) * hb[k] for k in range(3)) + vdot(loc_in_b, n_b)
                if pen > 0.0:
                    pb_w = vsub(cw, vmul(n, pen))
                    hits.append((100 + ci, cloc, b.to_local(pb_w), n, pen))
    if not hits:
        # Fallback single-point contact at midpoint along minimum-penetration axis
        pa_w = vadd(a.x, vmul(n, _box_support_extent(Ra, ha, n)))
        pb_w = vsub(b.x, vmul(n, _box_support_extent(Rb, hb, n)))
        hits.append((200, a.to_local(pa_w), b.to_local(pb_w), n, best_depth))
    if len(hits) > 4:
        hits.sort(key=lambda h: h[4], reverse=True)
        hits = hits[:4]
    return hits


def detect_contacts(w: AVBDWorld) -> list[Contact]:
    aabbs = [b.aabb() for b in w.bodies]
    contacts: list[Contact] = []
    n_b = len(w.bodies)
    for i in range(n_b):
        a = w.bodies[i]
        for j in range(i + 1, n_b):
            b = w.bodies[j]
            if not _can_collide(a, b):
                continue
            if not _aabb_overlap(aabbs[i], aabbs[j]):
                continue
            raw = []
            body_a, body_b = a, b
            if a.plane is not None:
                raw = _manifold_body_plane(b, a)
                body_a, body_b = a, b
            elif b.plane is not None:
                raw = _manifold_body_plane(a, b)
                body_a, body_b = b, a
            else:
                ta, tb = a.shape.attrs["type"], b.shape.attrs["type"]
                if ta == "sphere" and tb == "sphere":
                    raw = _manifold_sphere_sphere(a, b)
                elif ta == "box" and tb == "sphere":
                    raw = _manifold_box_sphere(a, b)
                elif ta == "sphere" and tb == "box":
                    raw = _manifold_box_sphere(b, a)
                    body_a, body_b = b, a
                elif ta == "box" and tb == "box":
                    raw = _manifold_box_box(a, b)
            mu = math.sqrt(body_a.mu * body_b.mu)
            e = math.sqrt(body_a.e * body_b.e)
            for feat, ra_loc, rb_loc, n, depth in raw:
                t1, t2 = tangent_basis(n)
                key = (body_a.id, body_b.id, feat)
                warm = w.warm_contacts.get(key)
                # Relative normal velocity at contact point
                va = vadd(body_a.v, vcross(body_a.omega, mat3_vec(body_a.rot(), ra_loc)))
                vb = vadd(body_b.v, vcross(body_b.omega, mat3_vec(body_b.rot(), rb_loc)))
                vn = vdot(vsub(vb, va), n)
                if warm is not None:
                    ln, lt1, lt2, kn, kt = warm
                    c = Contact(
                        key=key, a=body_a, b=body_b, ra_local=ra_loc, rb_local=rb_loc,
                        n=n, t1=t1, t2=t2, depth=depth, mu=mu, e=e,
                        lam_n=ln * AVBD_ALPHA * AVBD_GAMMA,
                        lam_t1=lt1 * AVBD_ALPHA * AVBD_GAMMA,
                        lam_t2=lt2 * AVBD_ALPHA * AVBD_GAMMA,
                        k_n=max(AVBD_PENALTY_FLOOR, kn * AVBD_GAMMA),
                        k_t=max(AVBD_PENALTY_FLOOR, kt * AVBD_GAMMA),
                        impact_vn=vn,
                        is_new=False,
                    )
                else:
                    ws = body_a.inv_m + body_b.inv_m
                    m_eff = (1.0 / ws) if ws > 0.0 else 1.0
                    k_init = max(AVBD_PENALTY_FLOOR, 1000.0 * m_eff)
                    c = Contact(
                        key=key, a=body_a, b=body_b, ra_local=ra_loc, rb_local=rb_loc,
                        n=n, t1=t1, t2=t2, depth=depth, mu=mu, e=e,
                        k_n=k_init, k_t=k_init,
                        impact_vn=vn,
                        is_new=True,
                    )
                contacts.append(c)
                pair = (min(body_a.id, body_b.id), max(body_a.id, body_b.id))
                w.contact_pairs.add(pair)
    return contacts


# ---------------------------------------------------------------------------
# AVBD Step: Inertial target -> Primal 6-DOF sweeps -> Dual/Penalty -> Velocity
# ---------------------------------------------------------------------------

def _contact_error(c: Contact):
    pa = c.a.to_world(c.ra_local)
    pb = c.b.to_world(c.rb_local)
    diff = vsub(pb, pa)
    # C_n = dot(pb - pa, n); penetration means C_n < 0
    cn = vdot(diff, c.n)
    ct1 = vdot(diff, c.t1)
    ct2 = vdot(diff, c.t2)
    return cn, ct1, ct2, pa, pb


def _joint_rows(jc: JointConstraint):
    """Return list of (row_idx, C_val, j_a6, j_b6, unilateral_sign) for a joint.
    unilateral_sign: 0 for bilateral, +1 for C >= 0, -1 for C <= 0.
    """
    pa = jc.a.to_world(jc.anchor_a)
    pb = jc.b.to_world(jc.anchor_b)
    ra = vsub(pa, jc.a.x)
    rb = vsub(pb, jc.b.x)
    rows = []

    def _lin_row(idx, c_val, dir_vec, uni=0):
        # C = dot(pb - pa, dir) => dC/dx_b = +dir, dC/dtheta_b = rb x dir
        # dC/dx_a = -dir, dC/dtheta_a = -(ra x dir)
        rxd_a = vcross(ra, dir_vec)
        rxd_b = vcross(rb, dir_vec)
        ja = [-dir_vec[0], -dir_vec[1], -dir_vec[2], -rxd_a[0], -rxd_a[1], -rxd_a[2]]
        jb = [dir_vec[0], dir_vec[1], dir_vec[2], rxd_b[0], rxd_b[1], rxd_b[2]]
        rows.append((idx, c_val, ja, jb, uni))

    def _ang_row(idx, c_val, axis_vec, uni=0):
        # C ~ dot(theta_b - theta_a, axis)
        ja = [0.0, 0.0, 0.0, -axis_vec[0], -axis_vec[1], -axis_vec[2]]
        jb = [0.0, 0.0, 0.0, axis_vec[0], axis_vec[1], axis_vec[2]]
        rows.append((idx, c_val, ja, jb, uni))

    if jc.jtype == "rod":
        d = vsub(pb, pa)
        dist = vnorm(d)
        n = vmul(d, 1.0 / dist) if dist > 1e-12 else [0.0, 0.0, 1.0]
        _lin_row(0, dist - jc.length, n)
    elif jc.jtype == "spherical":
        diff = vsub(pb, pa)
        for k in range(3):
            e = [1.0 if i == k else 0.0 for i in range(3)]
            _lin_row(k, diff[k], e)
    elif jc.jtype == "fixed":
        diff = vsub(pb, pa)
        for k in range(3):
            e = [1.0 if i == k else 0.0 for i in range(3)]
            _lin_row(k, diff[k], e)
        q_target = qmul(jc.a.q, jc.q_rel0)
        rot_err = qrot_diff(jc.b.q, q_target)
        for k in range(3):
            e = [1.0 if i == k else 0.0 for i in range(3)]
            _ang_row(3 + k, rot_err[k], e)
    elif jc.jtype == "hinge":
        diff = vsub(pb, pa)
        for k in range(3):
            e = [1.0 if i == k else 0.0 for i in range(3)]
            _lin_row(k, diff[k], e)
        ax_a = mat3_vec(jc.a.rot(), jc.axis_a)
        ax_b = mat3_vec(jc.b.rot(), jc.axis_b)
        t1, t2 = tangent_basis(ax_a)
        # Keep ax_b aligned with ax_a (perpendicular to t1, t2)
        c1 = vdot(ax_b, t1)
        c2 = vdot(ax_b, t2)
        # d(dot(ax_b, t1))/dtheta_b = dot(dtheta_b x ax_b, t1) = dot(ax_b x t1, dtheta_b)
        _ang_row(3, c1, vcross(ax_b, t1))
        _ang_row(4, c2, vcross(ax_b, t2))
        if jc.limit_low is not None or jc.limit_high is not None:
            q_target = qmul(jc.a.q, jc.q_rel0)
            rot_err = qrot_diff(jc.b.q, q_target)
            ang = vdot(rot_err, ax_a)
            if jc.limit_low is not None and ang < jc.limit_low:
                _ang_row(5, ang - jc.limit_low, ax_a, uni=1)
            elif jc.limit_high is not None and ang > jc.limit_high:
                _ang_row(5, ang - jc.limit_high, ax_a, uni=-1)
    elif jc.jtype == "slide":
        ax_a = mat3_vec(jc.a.rot(), jc.axis_a)
        t1, t2 = tangent_basis(ax_a)
        diff = vsub(pb, pa)
        _lin_row(0, vdot(diff, t1), t1)
        _lin_row(1, vdot(diff, t2), t2)
        q_target = qmul(jc.a.q, jc.q_rel0)
        rot_err = qrot_diff(jc.b.q, q_target)
        for k in range(3):
            e = [1.0 if i == k else 0.0 for i in range(3)]
            _ang_row(2 + k, rot_err[k], e)
        if jc.limit_low is not None or jc.limit_high is not None:
            s = vdot(diff, ax_a)
            if jc.limit_low is not None and s < jc.limit_low:
                _lin_row(5, s - jc.limit_low, ax_a, uni=1)
            elif jc.limit_high is not None and s > jc.limit_high:
                _lin_row(5, s - jc.limit_high, ax_a, uni=-1)
    return rows


def _log_event(events, t, a_id, b_id, speed, at):
    if sum(1 for e in events if {e["a"], e["b"]} == {a_id, b_id}) < EVENTS_PER_PAIR:
        events.append({"t": t, "a": a_id, "b": b_id, "speed": speed, "at": list(at)})


def avbd_step(
    w: AVBDWorld,
    t: float,
    events: list,
    iterations: int = AVBD_ITERATIONS,
    substeps: int = AVBD_SUBSTEPS,
):
    h = w.dt / substeps
    inv_h2 = 1.0 / (h * h)
    for _sub in range(substeps):
        F_ext = _external_forces(w)
        # 1. Inertial target & primal initialization
        for i, b in enumerate(w.bodies):
            b.x_prev = list(b.x)
            b.q_prev = list(b.q)
            if b.inv_m == 0.0:
                b.y_x = list(b.x)
                b.y_q = list(b.q)
                continue
            acc = vmul(F_ext[i], b.inv_m)
            b.y_x = vadd(vadd(b.x, vmul(b.v, h)), vmul(acc, h * h))
            b.y_q = b.q if b.lock_rotation else qintegrate(b.q, b.omega, h)
            b.x = list(b.y_x)
            b.q = list(b.y_q)

        # 2. Collision detection & warm-start
        contacts = detect_contacts(w)

        # Build incidence maps
        body_contacts: dict[str, list[Contact]] = {b.id: [] for b in w.bodies}
        for c in contacts:
            body_contacts[c.a.id].append(c)
            body_contacts[c.b.id].append(c)
        body_joints: dict[str, list[JointConstraint]] = {b.id: [] for b in w.bodies}
        for jc in w.joints:
            body_joints[jc.a.id].append(jc)
            body_joints[jc.b.id].append(jc)

        # Decay joint warm starts
        for jc in w.joints:
            for r in range(6):
                jc.lam[r] *= AVBD_ALPHA * AVBD_GAMMA
                jc.k[r] = max(AVBD_PENALTY_FLOOR, jc.k[r] * AVBD_GAMMA)

        # 3. Primal + Dual iterations
        for _it in range(iterations):
            for b in w.bodies:
                if b.inv_m == 0.0:
                    continue
                R = b.rot()
                I_w = world_inertia(R, b.I_local)
                # Inertial Hessian & gradient
                H = [[0.0] * 6 for _ in range(6)]
                g = [0.0] * 6
                mh2 = b.m * inv_h2
                dx = vsub(b.x, b.y_x)
                for k in range(3):
                    H[k][k] = mh2
                    g[k] = mh2 * dx[k]
                if b.lock_rotation:
                    for k in range(3, 6):
                        H[k][k] = 1.0
                        g[k] = 0.0
                else:
                    dq = qrot_diff(b.q, b.y_q)
                    for r in range(3):
                        for c_i in range(3):
                            val = I_w[r][c_i] * inv_h2
                            H[3 + r][3 + c_i] = val
                            g[3 + r] += val * dq[c_i]

                # Contacts incident to b
                for c in body_contacts[b.id]:
                    cn, ct1, ct2, pa, pb = _contact_error(c)
                    fn = c.lam_n + c.k_n * cn
                    if fn < 0.0:
                        sign = 1.0 if b is c.b else -1.0
                        r_arm = vsub(pb, b.x) if b is c.b else vsub(pa, b.x)
                        rxn = vcross(r_arm, c.n)
                        jn = [
                            sign * c.n[0], sign * c.n[1], sign * c.n[2],
                            sign * rxn[0], sign * rxn[1], sign * rxn[2],
                        ]
                        _add_rank1_6(H, g, jn, c.k_n, fn)
                        # Coulomb friction on t1, t2
                        if c.mu > 0.0:
                            ft1 = c.lam_t1 + c.k_t * ct1
                            ft2 = c.lam_t2 + c.k_t * ct2
                            ft_mag = math.hypot(ft1, ft2)
                            limit = c.mu * (-fn)
                            if ft_mag > limit and ft_mag > 1e-12:
                                sc = limit / ft_mag
                                ft1 *= sc
                                ft2 *= sc
                                kt_eff = c.k_t * sc
                            else:
                                kt_eff = c.k_t
                            rxt1 = vcross(r_arm, c.t1)
                            rxt2 = vcross(r_arm, c.t2)
                            jt1 = [
                                sign * c.t1[0], sign * c.t1[1], sign * c.t1[2],
                                sign * rxt1[0], sign * rxt1[1], sign * rxt1[2],
                            ]
                            jt2 = [
                                sign * c.t2[0], sign * c.t2[1], sign * c.t2[2],
                                sign * rxt2[0], sign * rxt2[1], sign * rxt2[2],
                            ]
                            _add_rank1_6(H, g, jt1, kt_eff, ft1)
                            _add_rank1_6(H, g, jt2, kt_eff, ft2)

                # Joints incident to b
                for jc in body_joints[b.id]:
                    for r_idx, c_val, ja, jb, uni in _joint_rows(jc):
                        k_eff = jc.k[r_idx]
                        if jc.compliance > 0.0:
                            k_eff = min(k_eff, 1.0 / (jc.compliance * inv_h2 + 1e-12))
                        f_val = jc.lam[r_idx] + k_eff * c_val
                        if uni == 1 and f_val > 0.0:
                            continue
                        if uni == -1 and f_val < 0.0:
                            continue
                        j_vec = jb if b is jc.b else ja
                        _add_rank1_6(H, g, j_vec, k_eff, f_val)

                # Solve 6x6 block and update pose
                delta = solve_6x6(H, [-v for v in g])
                b.x = vadd(b.x, delta[:3])
                if not b.lock_rotation:
                    b.q = qintegrate(b.q, delta[3:], 1.0)

            # Dual & penalty update
            for c in contacts:
                cn, ct1, ct2, _pa, _pb = _contact_error(c)
                fn = c.lam_n + c.k_n * cn
                if fn < 0.0:
                    c.lam_n = fn
                    c.k_n = min(AVBD_PENALTY_CAP, c.k_n + AVBD_BETA * abs(cn))
                    if -fn > w.peak_contact_force:
                        w.peak_contact_force = -fn
                    if c.mu > 0.0:
                        ft1 = c.lam_t1 + c.k_t * ct1
                        ft2 = c.lam_t2 + c.k_t * ct2
                        ft_mag = math.hypot(ft1, ft2)
                        limit = c.mu * (-fn)
                        if ft_mag > limit and ft_mag > 1e-12:
                            sc = limit / ft_mag
                            c.lam_t1 = ft1 * sc
                            c.lam_t2 = ft2 * sc
                        else:
                            c.lam_t1 = ft1
                            c.lam_t2 = ft2
                            c.k_t = min(AVBD_PENALTY_CAP, c.k_t + AVBD_BETA * math.hypot(ct1, ct2))
                else:
                    c.lam_n = 0.0
                    c.lam_t1 = 0.0
                    c.lam_t2 = 0.0

            for jc in w.joints:
                for r_idx, c_val, _ja, _jb, uni in _joint_rows(jc):
                    k_eff = jc.k[r_idx]
                    if jc.compliance > 0.0:
                        k_eff = min(k_eff, 1.0 / (jc.compliance * inv_h2 + 1e-12))
                    f_val = jc.lam[r_idx] + k_eff * c_val
                    if uni == 1:
                        f_val = min(0.0, f_val)
                    elif uni == -1:
                        f_val = max(0.0, f_val)
                    jc.lam[r_idx] = f_val
                    jc.k[r_idx] = min(AVBD_PENALTY_CAP, jc.k[r_idx] + AVBD_BETA * abs(c_val))

        # 4. Velocity reconstruction + restitution bounce for new impacts
        for b in w.bodies:
            if b.inv_m == 0.0:
                continue
            b.v = vmul(vsub(b.x, b.x_prev), 1.0 / h)
            if not b.lock_rotation:
                b.omega = vmul(qrot_diff(b.q, b.q_prev), 1.0 / h)

        # Restitution velocity correction & contact event logging
        bounced_pairs = set()
        for c in contacts:
            pair = (c.a.id, c.b.id)
            if pair in bounced_pairs:
                continue
            vn_in = c.impact_vn
            if vn_in < -2.0 * max(0.0, -vdot(w.g, c.n)) * h - 1e-4:
                bounced_pairs.add(pair)
                if c.e > 0.0:
                    ws = c.a.inv_m + c.b.inv_m
                    if ws > 0.0:
                        # Current post-solve normal velocity is ~0; add bounce -e * vn_in
                        j_bounce = (-c.e * vn_in) / ws
                        if c.a.inv_m > 0.0:
                            c.a.v = vsub(c.a.v, vmul(c.n, j_bounce * c.a.inv_m))
                        if c.b.inv_m > 0.0:
                            c.b.v = vadd(c.b.v, vmul(c.n, j_bounce * c.b.inv_m))
                at = c.b.x if c.b.inv_m > 0.0 else c.a.x
                _log_event(events, t + h, c.b.id if c.b.inv_m > 0.0 else c.a.id, c.a.id if c.b.inv_m > 0.0 else c.b.id, -vn_in, at)

        # Persist warm-start cache & measure post-solve residual penetration
        for c in contacts:
            cn, _ct1, _ct2, _pa, _pb = _contact_error(c)
            if -cn > w.max_penetration:
                w.max_penetration = -cn
        w.warm_contacts = {
            c.key: (c.lam_n, c.lam_t1, c.lam_t2, c.k_n, c.k_t)
            for c in contacts
            if c.lam_n < 0.0
        }


def avbd_energy(w: AVBDWorld) -> float:
    e = 0.0
    for b in w.bodies:
        if b.inv_m > 0.0:
            e += 0.5 * b.m * vdot(b.v, b.v) - b.m * vdot(w.g, b.x)
            if not b.lock_rotation:
                I_w = world_inertia(b.rot(), b.I_local)
                e += 0.5 * vdot(b.omega, mat3_vec(I_w, b.omega))
    for sp in w.springs:
        d = vnorm(vsub(w.by_id[sp["b"]].x, w.by_id[sp["a"]].x)) - sp["rest_length"]
        e += 0.5 * sp["stiffness"] * d * d
    return e


def _body_tilt_rad(b: AVBDBody) -> float:
    up = mat3_vec(b.rot(), [0.0, 0.0, 1.0])
    cos_t = max(-1.0, min(1.0, up[2]))
    return math.acos(cos_t)


def simulate_avbd(
    tree: Node,
    trace_every: int = 0,
    iterations: int = AVBD_ITERATIONS,
    substeps: int = AVBD_SUBSTEPS,
):
    """Run the universe with 6-DOF AVBD to t_end; return (observations, samples)."""
    w = build_avbd_world(tree)
    dt = w.dt
    steps = max(1, math.ceil(w.t_end / dt - 1e-9))
    dyn = [b for b in w.bodies if b.inv_m > 0.0]
    track = {b.id: {"z_max": b.x[2], "t_z_max": 0.0, "x0": list(b.x)} for b in dyn}
    events: list = []
    samples = []
    e0 = avbd_energy(w)
    t = 0.0
    for k in range(steps):
        w.dt = min(dt, w.t_end - k * dt)
        avbd_step(w, t, events, iterations=iterations, substeps=substeps)
        t = k * dt + w.dt
        if not all(math.isfinite(c) for b in dyn for c in b.x + b.v + b.q + b.omega):
            raise ValueError(f"AVBD simulation diverged at t={t:g} s; dt={w.dt:g} s is too large")
        for b in dyn:
            tr = track[b.id]
            if b.x[2] > tr["z_max"]:
                tr["z_max"], tr["t_z_max"] = b.x[2], t
        if trace_every and (k + 1) % trace_every == 0:
            samples.append((t, [(b.id, list(b.x), list(b.v)) for b in dyn]))
    w.dt = dt
    obs = {
        "steps": steps,
        "integrator": "avbd",
        "energy": {"start": e0, "end": avbd_energy(w)},
        "events": events,
        "bodies": {},
        "avbd": {
            "max_penetration": w.max_penetration,
            "peak_contact_force": w.peak_contact_force,
            "contact_pairs": sorted([list(p) for p in w.contact_pairs]),
            "final_speeds": {b.id: vnorm(b.v) for b in dyn},
            "tilt_angles": {b.id: _body_tilt_rad(b) for b in dyn},
        },
    }
    for b in dyn:
        tr = track[b.id]
        o = {
            "position": list(b.x),
            "velocity": list(b.v),
            "quaternion": list(b.q),
            "angular_velocity": list(b.omega),
            "z_max": tr["z_max"],
            "t_z_max": tr["t_z_max"],
            "displacement": vnorm(vsub(b.x, tr["x0"])),
        }
        first = next((e for e in events if b.id in (e["a"], e["b"])), None)
        if first:
            o["first_contact"] = {
                "t": first["t"],
                "with": first["b"] if first["a"] == b.id else first["a"],
                "speed": first["speed"],
                "range": first["at"][0] - tr["x0"][0] if first["a"] == b.id else None,
            }
        for fl in w.fluids:
            o["submerged"] = _submerged(b, fl) / b.vol if b.vol else 0.0
        obs["bodies"][b.id] = o
    return obs, samples
