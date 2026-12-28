import Lean.Data.Json

/-!
# ObjectTree(MECHANICS)

The grammar of a water universe and an independent well-formedness check of
`tree.json`, written apart from `water/tree.py` `validate`; CI requires both to
report the same errors.
-/

open Lean

namespace Water

inductive Kind where
  | universe | field | body | shape | material | joint
  deriving DecidableEq, Repr

def Kind.ofString? : String → Option Kind
  | "universe" => some .universe
  | "field" => some .field
  | "body" => some .body
  | "shape" => some .shape
  | "material" => some .material
  | "joint" => some .joint
  | _ => none

def Kind.name : Kind → String
  | .universe => "universe" | .field => "field" | .body => "body"
  | .shape => "shape" | .material => "material" | .joint => "joint"

/-- Which kinds may sit directly under which. -/
def allowed : Kind → Kind → Bool
  | .universe, .field | .universe, .body | .universe, .joint => true
  | .body, .shape | .body, .material => true
  | _, _ => false

theorem universe_is_never_a_child (k : Kind) : allowed k .universe = false := by
  cases k <;> rfl

theorem leaves (k c : Kind) (h : k ≠ .universe ∧ k ≠ .body) : allowed k c = false := by
  cases k <;> cases c <;> simp_all [allowed]

/-- Every allowed edge goes down one level, so a well-formed tree has depth at most 3. -/
def level : Kind → Nat
  | .universe => 0 | .field | .body | .joint => 1 | .shape | .material => 2

theorem allowed_descends (k c : Kind) (h : allowed k c = true) : level c = level k + 1 := by
  cases k <;> cases c <;> simp_all [allowed, level]

def types : Kind → List String
  | .field => ["gravity", "fluid"]
  | .shape => ["sphere", "box", "point", "plane"]
  | .joint => ["spring", "rod", "spherical", "fixed", "hinge", "slide"]
  | _ => []

def integrators : List String := ["velocity-verlet", "avbd"]

def supportRelations : List String :=
  ["supported_by", "on_surface", "attached_to", "inside", "hinged_to"]

structure Node where
  kind : String
  id : String
  attrs : Json
  children : List Node

partial def Node.ofJson? (j : Json) : Except String Node := do
  let kind ← j.getObjValAs? String "kind"
  let id ← j.getObjValAs? String "id"
  let attrs := (j.getObjVal? "attrs").toOption.getD (Json.mkObj [])
  let cs := ((j.getObjVal? "children").toOption.bind (·.getArr?.toOption)).getD #[]
  let children ← cs.toList.mapM Node.ofJson?
  return { kind, id, attrs, children }

partial def Node.walk (n : Node) : List Node := n :: n.children.flatMap Node.walk

def get? (n : Node) (k : String) : Option Json := (n.attrs.getObjVal? k).toOption

def num? : Option Json → Option JsonNumber
  | some (.num x) => some x
  | _ => none

def str? : Option Json → Option String
  | some (.str s) => some s
  | _ => none

def npos (x : JsonNumber) : Bool := x.mantissa > 0
def nnonneg (x : JsonNumber) : Bool := x.mantissa ≥ 0
def nleOne (x : JsonNumber) : Bool := x.mantissa ≤ (10 ^ x.exponent : Nat)

def isPos (j : Option Json) : Bool := (num? j).any npos
def isNonneg (j : Option Json) : Bool := (num? j).any nnonneg
def isUnit (j : Option Json) : Bool := (num? j).any fun x => nnonneg x && nleOne x

def vec? : Option Json → Option (List JsonNumber)
  | some (.arr xs) =>
    if xs.size = 3 then xs.toList.mapM fun | .num x => some x | _ => none else none
  | _ => none

def vec4? : Option Json → Option (List JsonNumber)
  | some (.arr xs) =>
    if xs.size = 4 then xs.toList.mapM fun | .num x => some x | _ => none else none
  | _ => none

def isBool : Option Json → Bool
  | some (.bool _) => true
  | _ => false

def isNonnegInt (j : Option Json) : Bool :=
  (num? j).any fun x => x.mantissa ≥ 0 && x.exponent == 0

def nle (x y : JsonNumber) : Bool :=
  x.mantissa * (10 ^ y.exponent : Int) ≤ y.mantissa * (10 ^ x.exponent : Int)

def isStatic (n : Node) : Bool := get? n "static" == some (.bool true)

def typeOf (n : Node) : String := (str? (get? n "type")).getD "None"

def shapeOf (n : Node) : List Node := n.children.filter (·.kind == "shape")

def nodeErrors (bodyIds dynIds : List String) (n : Node) : List String := Id.run do
  let mut e : List String := []
  let err := fun (m : String) => s!"{n.id}: {m}"
  let k := Kind.ofString? n.kind
  for c in n.children do
    let ok := match k, Kind.ofString? c.kind with
      | some k, some ck => allowed k ck
      | _, _ => false
    if !ok then e := e ++ [err s!"{c.kind} may not be a child of {n.kind}"]
  if let some kk := k then
    if !(types kk).isEmpty && !(types kk).contains (typeOf n) then
      e := e ++ [err s!"unknown {n.kind} type {typeOf n}"]
  match k with
  | some .universe =>
    for f in ["dt", "t_end"] do
      if !isPos (get? n f) then e := e ++ [err s!"{f} must be > 0"]
    if let some iv := get? n "integrator" then
      let s := (str? (some iv)).getD "None"
      if !integrators.contains s then e := e ++ [err s!"unknown integrator {s}"]
  | some .body =>
    if (shapeOf n).length != 1 then e := e ++ [err "body needs exactly one shape"]
    if (n.children.filter (·.kind == "material")).length > 1 then e := e ++ [err "body has more than one material"]
    for f in ["position", "velocity"] do
      if (vec? (get? n f)).isNone then e := e ++ [err s!"{f} must be a 3-vector"]
    if isStatic n then
      if (get? n "mass").isSome then e := e ++ [err "static body has a mass"]
    else if !isPos (get? n "mass") then e := e ++ [err "mass must be > 0"]
    if ((shapeOf n).head?.any (typeOf · == "plane")) && !isStatic n then
      e := e ++ [err "a plane must be static"]
    if (get? n "quaternion").isSome && !((vec4? (get? n "quaternion")).any (·.any (·.mantissa != 0))) then
      e := e ++ [err "quaternion must be a nonzero 4-vector"]
    if (get? n "angular_velocity").isSome && (vec? (get? n "angular_velocity")).isNone then
      e := e ++ [err "angular_velocity must be a 3-vector"]
    if (get? n "lock_rotation").isSome && !isBool (get? n "lock_rotation") then
      e := e ++ [err "lock_rotation must be a bool"]
    for f in ["collision_group", "collision_mask"] do
      if (get? n f).isSome && !isNonnegInt (get? n f) then
        e := e ++ [err s!"{f} must be a non-negative int"]
    if let some sv := get? n "support" then
      let s := (str? (some sv)).getD "None"
      if s == n.id then e := e ++ [err "support cannot be self"]
      else if !bodyIds.contains s then e := e ++ [err s!"support {s} is not a body"]
    if let some rv := get? n "support_relation" then
      let r := (str? (some rv)).getD "None"
      if !supportRelations.contains r then e := e ++ [err s!"unknown support_relation {r}"]
  | some .shape =>
    let t := typeOf n
    if t == "sphere" && !isPos (get? n "radius") then e := e ++ [err "radius must be > 0"]
    if t == "box" && !((vec? (get? n "size")).any (·.all npos)) then
      e := e ++ [err "size must be a positive 3-vector"]
    if t == "plane" && !((vec? (get? n "normal")).any (·.any (·.mantissa != 0)) && (num? (get? n "offset")).isSome) then
      e := e ++ [err "plane needs a nonzero normal and an offset"]
  | some .material =>
    if !isPos (get? n "density") then e := e ++ [err "density must be > 0"]
    if !isUnit (get? n "restitution") then e := e ++ [err "restitution must be in [0, 1]"]
    if !isNonneg (get? n "friction") then e := e ++ [err "friction must be >= 0"]
  | some .field =>
    if typeOf n == "gravity" && (vec? (get? n "g")).isNone then e := e ++ [err "g must be a 3-vector"]
    if typeOf n == "fluid" then
      if !isPos (get? n "density") then e := e ++ [err "fluid density must be > 0"]
      if !isNonneg (get? n "viscosity") then e := e ++ [err "viscosity must be >= 0"]
      if (get? n "surface").isSome && (num? (get? n "surface")).isNone then e := e ++ [err "surface must be a number"]
  | some .joint =>
    let a := (str? (get? n "a")).getD "None"
    let b := (str? (get? n "b")).getD "None"
    for x in [a, b] do
      if !bodyIds.contains x then e := e ++ [err s!"end {x} is not a body"]
    if a == b then e := e ++ [err "joint ends must differ"]
    else if !(dynIds.contains a || dynIds.contains b) then e := e ++ [err "joint needs a dynamic end"]
    let jt := typeOf n
    if jt == "spring" then
      if !isPos (get? n "stiffness") then e := e ++ [err "stiffness must be > 0"]
      if !isNonneg (get? n "rest_length") then e := e ++ [err "rest_length must be >= 0"]
      if !isNonneg (get? n "damping") then e := e ++ [err "damping must be >= 0"]
    if jt == "rod" && !isPos (get? n "length") then e := e ++ [err "length must be > 0"]
    if ["spherical", "fixed", "hinge", "slide"].contains jt then
      for f in ["anchor_a", "anchor_b"] do
        if (get? n f).isSome && (vec? (get? n f)).isNone then
          e := e ++ [err s!"{f} must be a 3-vector"]
      if ["hinge", "slide"].contains jt && !((vec? (get? n "axis")).any (·.any (·.mantissa != 0))) then
        e := e ++ [err "axis must be a nonzero 3-vector"]
      for f in ["limit_low", "limit_high"] do
        if (get? n f).isSome && (num? (get? n f)).isNone then
          e := e ++ [err s!"{f} must be a number"]
      if let (some lo, some hi) := (num? (get? n "limit_low"), num? (get? n "limit_high")) then
        if !nle lo hi then e := e ++ [err "limit_low must be <= limit_high"]
      if (get? n "compliance").isSome && !isNonneg (get? n "compliance") then
        e := e ++ [err "compliance must be >= 0"]
      if (get? n "damping").isSome && !isNonneg (get? n "damping") then
        e := e ++ [err "damping must be >= 0"]
  | none => pure ()
  return e

def errors (root : Node) : List String :=
  let nodes := root.walk
  let ids := nodes.map (·.id)
  let dups := (ids.filter fun i => ids.count i > 1).eraseDups.mergeSort (fun a b => decide (a ≤ b))
  let bodies := root.children.filter (·.kind == "body")
  let bodyIds := bodies.map (·.id)
  let dynIds := (bodies.filter (!isStatic ·)).map (·.id)
  let rootErr := if root.kind == "universe" then [] else [s!"{root.id}: root kind is {root.kind}, not universe"]
  rootErr ++ dups.map (s!"{·}: duplicate id") ++ nodes.flatMap (nodeErrors bodyIds dynIds)

end Water
