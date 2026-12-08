"""Write an ObjectTree(MECHANICS) as a Verse module (https://github.com/verselang/book)."""

from __future__ import annotations

from decimal import Decimal

from .tree import ENGINE, Node, tree_id

PRELUDE = '''vec3 := struct<computes>:
    X : float = 0.0
    Y : float = 0.0
    Z : float = 0.0

shape_type := enum:
    Sphere
    Box
    Point
    Plane

shape := struct:
    Type : shape_type = shape_type.Point
    Radius : float = 0.0
    Size : vec3 = vec3{}
    Normal : vec3 = vec3{}
    Offset : float = 0.0

material := struct:
    Name : string = ""
    Density : float = 0.0
    Restitution : float = 0.0
    Friction : float = 0.0

body := struct:
    Id : string = ""
    Static : logic = false
    Mass : float = 0.0
    Position : vec3 = vec3{}
    Velocity : vec3 = vec3{}
    Shape : shape = shape{}
    Material : material = material{}

field_type := enum:
    Gravity
    Fluid

force_field := struct:
    Id : string = ""
    Type : field_type = field_type.Gravity
    G : vec3 = vec3{}
    Medium : string = ""
    Density : float = 0.0
    Viscosity : float = 0.0
    Surface : ?float = false

joint_type := enum:
    Spring
    Rod

joint := struct:
    Id : string = ""
    Type : joint_type = joint_type.Rod
    A : string = ""
    B : string = ""
    Stiffness : float = 0.0
    RestLength : float = 0.0
    Damping : float = 0.0
    Length : float = 0.0

universe := struct:
    Id : string = ""
    Dt : float = 0.0
    TEnd : float = 0.0
    Fields : []force_field = array{}
    Bodies : []body = array{}
    Joints : []joint = array{}

Add(A:vec3, B:vec3)<computes>:vec3 = vec3{X := A.X + B.X, Y := A.Y + B.Y, Z := A.Z + B.Z}

Scale(A:vec3, S:float)<computes>:vec3 = vec3{X := A.X * S, Y := A.Y * S, Z := A.Z * S}

# One velocity-Verlet step under a uniform field G only: the case lean/Water/Verlet.lean proves exact.
FreeStep(B:body, G:vec3, Dt:float)<computes>:body =
    if (B.Static?):
        B
    else:
        body{
            Id := B.Id
            Static := B.Static
            Mass := B.Mass
            Position := Add(B.Position, Add(Scale(B.Velocity, Dt), Scale(G, 0.5 * Dt * Dt)))
            Velocity := Add(B.Velocity, Scale(G, Dt))
            Shape := B.Shape
            Material := B.Material
        }

Step(U:universe, G:vec3)<computes>:universe =
    universe{
        Id := U.Id
        Dt := U.Dt
        TEnd := U.TEnd
        Fields := U.Fields
        Bodies := for (B : U.Bodies) { FreeStep(B, G, U.Dt) }
        Joints := U.Joints
    }
'''


def vf(x) -> str:
    s = format(Decimal(repr(float(x))), "f")
    if "." not in s:
        s += ".0"
    return "0.0" if s in ("-0.0", "-0") else s


def vs(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("{", "\\{").replace("}", "\\}") + '"'


def vv(v) -> str:
    return f"vec3{{X := {vf(v[0])}, Y := {vf(v[1])}, Z := {vf(v[2])}}}"


def _body(b: Node) -> str:
    a = b.attrs
    sh = b.child("shape").attrs
    parts = [f"Id := {vs(b.id)}", f"Static := {'true' if a.get('static') else 'false'}"]
    if "mass" in a:
        parts.append(f"Mass := {vf(a['mass'])}")
    parts += [f"Position := {vv(a['position'])}", f"Velocity := {vv(a['velocity'])}"]
    s = [f"Type := shape_type.{sh['type'].capitalize()}"]
    if "radius" in sh:
        s.append(f"Radius := {vf(sh['radius'])}")
    if "size" in sh:
        s.append(f"Size := {vv(sh['size'])}")
    if "normal" in sh:
        s += [f"Normal := {vv(sh['normal'])}", f"Offset := {vf(sh['offset'])}"]
    parts.append("Shape := shape{" + ", ".join(s) + "}")
    m = b.child("material")
    if m:
        ma = m.attrs
        parts.append(f"Material := material{{Name := {vs(ma['name'])}, Density := {vf(ma['density'])}, "
                     f"Restitution := {vf(ma['restitution'])}, Friction := {vf(ma['friction'])}}}")
    return "body{" + ", ".join(parts) + "}"


def _field(f: Node) -> str:
    a = f.attrs
    parts = [f"Id := {vs(f.id)}", f"Type := field_type.{a['type'].capitalize()}"]
    if a["type"] == "gravity":
        parts.append(f"G := {vv(a['g'])}")
    else:
        parts += [f"Medium := {vs(a['medium'])}", f"Density := {vf(a['density'])}", f"Viscosity := {vf(a['viscosity'])}"]
        if "surface" in a:
            parts.append(f"Surface := option{{{vf(a['surface'])}}}")
    return "force_field{" + ", ".join(parts) + "}"


def _joint(j: Node) -> str:
    a = j.attrs
    parts = [f"Id := {vs(j.id)}", f"Type := joint_type.{a['type'].capitalize()}", f"A := {vs(a['a'])}", f"B := {vs(a['b'])}"]
    if a["type"] == "spring":
        parts += [f"Stiffness := {vf(a['stiffness'])}", f"RestLength := {vf(a['rest_length'])}", f"Damping := {vf(a['damping'])}"]
    else:
        parts.append(f"Length := {vf(a['length'])}")
    return "joint{" + ", ".join(parts) + "}"


def _array(items) -> str:
    if not items:
        return "array{}"
    return "array{\n" + ",\n".join("            " + x for x in items) + "\n        }"


def to_verse(tree: Node) -> str:
    text = " ".join(tree.read.get("text", "").split())
    g = [0.0, 0.0, 0.0]
    for f in tree.children:
        if f.kind == "field" and f.attrs["type"] == "gravity":
            g = [g[i] + f.attrs["g"][i] for i in range(3)]
    kids = lambda k, fn: [fn(c) for c in tree.children if c.kind == k]  # noqa: E731
    return (f"# {ENGINE} universe {tree_id(tree)}\n# read: {text}\n\n{PRELUDE}\n"
            f"BlueprintG<public>:vec3 = {vv(g)}\n\n"
            "Blueprint<public>:universe =\n    universe{\n"
            f"        Id := {vs(tree_id(tree))}\n        Dt := {vf(tree.attrs['dt'])}\n        TEnd := {vf(tree.attrs['t_end'])}\n"
            f"        Fields := {_array(kids('field', _field))}\n"
            f"        Bodies := {_array(kids('body', _body))}\n"
            f"        Joints := {_array(kids('joint', _joint))}\n    }}\n")
