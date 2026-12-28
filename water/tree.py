"""ObjectTree(MECHANICS): the typed tree every universe is written as."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

ENGINE = "water/0"

CHILDREN = {
    "universe": {"field", "body", "joint"},
    "body": {"shape", "material"},
    "field": set(),
    "shape": set(),
    "material": set(),
    "joint": set(),
}

TYPES = {
    "field": {"gravity", "fluid"},
    "shape": {"sphere", "box", "point", "plane"},
    "joint": {"spring", "rod", "spherical", "fixed", "hinge", "slide"},
}

INTEGRATORS = {"velocity-verlet", "avbd"}
SUPPORT_RELATIONS = {"supported_by", "on_surface", "attached_to", "inside", "hinged_to"}


@dataclass
class Node:
    kind: str
    id: str
    attrs: dict = field(default_factory=dict)
    children: list["Node"] = field(default_factory=list)
    read: dict = field(default_factory=dict)
    assumed: list = field(default_factory=list)

    def set(self, key, value, read=None):
        self.attrs[key] = value
        if read is None:
            if key not in self.assumed:
                self.assumed.append(key)
        else:
            self.read[key] = read
            if key in self.assumed:
                self.assumed.remove(key)
        return self

    def fix(self, key, value):
        """Set a structural attribute: implied by the kind of scene, neither read nor assumed."""
        self.attrs[key] = value
        self.read.pop(key, None)
        if key in self.assumed:
            self.assumed.remove(key)
        return self

    def child(self, kind):
        return next((c for c in self.children if c.kind == kind), None)

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def to_json(self):
        out = {"kind": self.kind, "id": self.id, "attrs": dict(self.attrs), "children": [c.to_json() for c in self.children]}
        if self.read:
            out["read"] = dict(self.read)
        if self.assumed:
            out["assumed"] = sorted(self.assumed)
        return out

    @staticmethod
    def from_json(obj):
        return Node(obj["kind"], obj["id"], dict(obj.get("attrs", {})), [Node.from_json(c) for c in obj.get("children", [])],
                    dict(obj.get("read", {})), list(obj.get("assumed", [])))


def _physics(j):
    return {"kind": j["kind"], "id": j["id"], "attrs": j["attrs"], "children": [_physics(c) for c in j["children"]]}


def canonical(tree: Node) -> bytes:
    """The universe itself, without provenance: two prompts that describe the same physics share an id."""
    return json.dumps(_physics(tree.to_json()), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def tree_id(tree: Node) -> str:
    return "sha256:" + hashlib.sha256(canonical(tree)).hexdigest()


def bodies(tree):
    return [c for c in tree.children if c.kind == "body"]


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _vec(v):
    return isinstance(v, list) and len(v) == 3 and all(_num(x) for x in v)


def _vec4(v):
    return isinstance(v, list) and len(v) == 4 and all(_num(x) for x in v)


def _nonneg_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def validate(tree: Node) -> list[str]:
    """Well-formedness of an ObjectTree(MECHANICS); `lean/` checks the same rules independently."""
    errs = []
    if tree.kind != "universe":
        errs.append(f"{tree.id}: root kind is {tree.kind}, not universe")
    ids = [n.id for n in tree.walk()]
    for i in sorted({i for i in ids if ids.count(i) > 1}):
        errs.append(f"{i}: duplicate id")
    body_ids = {b.id for b in bodies(tree)}
    dynamic_ids = {b.id for b in bodies(tree) if b.attrs.get("static") is not True}
    for n in tree.walk():
        a = n.attrs
        for c in n.children:
            if c.kind not in CHILDREN.get(n.kind, set()):
                errs.append(f"{n.id}: {c.kind} may not be a child of {n.kind}")
        if n.kind in TYPES and a.get("type") not in TYPES[n.kind]:
            errs.append(f"{n.id}: unknown {n.kind} type {a.get('type')}")
        if n.kind == "universe":
            for k in ("dt", "t_end"):
                if not (_num(a.get(k)) and a[k] > 0):
                    errs.append(f"{n.id}: {k} must be > 0")
            if "integrator" in a and a["integrator"] not in INTEGRATORS:
                errs.append(f"{n.id}: unknown integrator {a.get('integrator')}")
        elif n.kind == "body":
            shapes = [c for c in n.children if c.kind == "shape"]
            if len(shapes) != 1:
                errs.append(f"{n.id}: body needs exactly one shape")
            if len([c for c in n.children if c.kind == "material"]) > 1:
                errs.append(f"{n.id}: body has more than one material")
            for k in ("position", "velocity"):
                if not _vec(a.get(k)):
                    errs.append(f"{n.id}: {k} must be a 3-vector")
            if a.get("static") is True:
                if "mass" in a:
                    errs.append(f"{n.id}: static body has a mass")
            elif not (_num(a.get("mass")) and a["mass"] > 0):
                errs.append(f"{n.id}: mass must be > 0")
            if shapes and shapes[0].attrs.get("type") == "plane" and a.get("static") is not True:
                errs.append(f"{n.id}: a plane must be static")
            if "quaternion" in a and not (_vec4(a["quaternion"]) and any(a["quaternion"])):
                errs.append(f"{n.id}: quaternion must be a nonzero 4-vector")
            if "angular_velocity" in a and not _vec(a["angular_velocity"]):
                errs.append(f"{n.id}: angular_velocity must be a 3-vector")
            if "lock_rotation" in a and not isinstance(a["lock_rotation"], bool):
                errs.append(f"{n.id}: lock_rotation must be a bool")
            for k in ("collision_group", "collision_mask"):
                if k in a and not _nonneg_int(a[k]):
                    errs.append(f"{n.id}: {k} must be a non-negative int")
            if "support" in a:
                sup = a["support"]
                if sup == n.id:
                    errs.append(f"{n.id}: support cannot be self")
                elif sup not in body_ids:
                    errs.append(f"{n.id}: support {sup} is not a body")
            if "support_relation" in a and a["support_relation"] not in SUPPORT_RELATIONS:
                errs.append(f"{n.id}: unknown support_relation {a.get('support_relation')}")
        elif n.kind == "shape":
            t = a.get("type")
            if t == "sphere" and not (_num(a.get("radius")) and a["radius"] > 0):
                errs.append(f"{n.id}: radius must be > 0")
            if t == "box" and not (_vec(a.get("size")) and all(x > 0 for x in a["size"])):
                errs.append(f"{n.id}: size must be a positive 3-vector")
            if t == "plane" and not (_vec(a.get("normal")) and any(a["normal"]) and _num(a.get("offset"))):
                errs.append(f"{n.id}: plane needs a nonzero normal and an offset")
        elif n.kind == "material":
            if not (_num(a.get("density")) and a["density"] > 0):
                errs.append(f"{n.id}: density must be > 0")
            if not (_num(a.get("restitution")) and 0 <= a["restitution"] <= 1):
                errs.append(f"{n.id}: restitution must be in [0, 1]")
            if not (_num(a.get("friction")) and a["friction"] >= 0):
                errs.append(f"{n.id}: friction must be >= 0")
        elif n.kind == "field":
            if a.get("type") == "gravity" and not _vec(a.get("g")):
                errs.append(f"{n.id}: g must be a 3-vector")
            if a.get("type") == "fluid":
                if not (_num(a.get("density")) and a["density"] > 0):
                    errs.append(f"{n.id}: fluid density must be > 0")
                if not (_num(a.get("viscosity")) and a["viscosity"] >= 0):
                    errs.append(f"{n.id}: viscosity must be >= 0")
                if "surface" in a and not _num(a["surface"]):
                    errs.append(f"{n.id}: surface must be a number")
        elif n.kind == "joint":
            ends = (a.get("a"), a.get("b"))
            for e in ends:
                if e not in body_ids:
                    errs.append(f"{n.id}: end {e} is not a body")
            if ends[0] == ends[1]:
                errs.append(f"{n.id}: joint ends must differ")
            elif not any(e in dynamic_ids for e in ends):
                errs.append(f"{n.id}: joint needs a dynamic end")
            jt = a.get("type")
            if jt == "spring":
                if not (_num(a.get("stiffness")) and a["stiffness"] > 0):
                    errs.append(f"{n.id}: stiffness must be > 0")
                if not (_num(a.get("rest_length")) and a["rest_length"] >= 0):
                    errs.append(f"{n.id}: rest_length must be >= 0")
                if not (_num(a.get("damping")) and a["damping"] >= 0):
                    errs.append(f"{n.id}: damping must be >= 0")
            if jt == "rod" and not (_num(a.get("length")) and a["length"] > 0):
                errs.append(f"{n.id}: length must be > 0")
            if jt in ("spherical", "fixed", "hinge", "slide"):
                for k in ("anchor_a", "anchor_b"):
                    if k in a and not _vec(a[k]):
                        errs.append(f"{n.id}: {k} must be a 3-vector")
                if jt in ("hinge", "slide") and not (_vec(a.get("axis")) and any(a["axis"])):
                    errs.append(f"{n.id}: axis must be a nonzero 3-vector")
                for k in ("limit_low", "limit_high"):
                    if k in a and not _num(a[k]):
                        errs.append(f"{n.id}: {k} must be a number")
                if "limit_low" in a and "limit_high" in a and _num(a["limit_low"]) and _num(a["limit_high"]) and a["limit_low"] > a["limit_high"]:
                    errs.append(f"{n.id}: limit_low must be <= limit_high")
                if "compliance" in a and not (_num(a["compliance"]) and a["compliance"] >= 0):
                    errs.append(f"{n.id}: compliance must be >= 0")
                if "damping" in a and not (_num(a["damping"]) and a["damping"] >= 0):
                    errs.append(f"{n.id}: damping must be >= 0")
    return errs
