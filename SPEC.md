# ObjectTree(MECHANICS), engine `water/0`

SI units, z up, `g = 9.80665 m/s²` unless read otherwise.

## Tree

```
universe {dt, t_end}
├── field  {type: gravity, g: vec3}
├── field  {type: fluid, medium, density, viscosity, surface?: z}   no surface = fills space
├── body   {name, static, mass (dynamic only), position: vec3, velocity: vec3}
│   ├── shape    {type: sphere, radius | box, size: vec3 | point | plane, normal: vec3, offset}
│   └── material {name, density, restitution ∈ [0,1], friction ≥ 0}
└── joint  {type: spring, a, b, stiffness, rest_length, damping | rod, a, b, length}
```

A node is `{kind, id, attrs, children, read?, assumed?}`. `read` maps an attribute to the words it was read from; `assumed` lists attributes that took a default. Structural attributes implied by the scene (a ground plane's `static`, a joint's ends) are in neither.

Well-formedness, checked by both `water/tree.py` `validate` and `lean/Water/Tree.lean` `errors` (CI requires identical output):

- the root is a `universe`; ids are unique;
- children follow the tree above (`Water.allowed`; the Lean file proves no edge leads back to `universe` and the tree has depth ≤ 3);
- field, shape and joint `type`s are known;
- `dt`, `t_end`, masses, radii, box sizes, densities, stiffness and rod lengths are > 0; restitution ∈ [0, 1]; friction, viscosity, damping and rest length ≥ 0;
- a body has one shape and at most one material; static bodies have no mass; planes are static;
- joint ends are two different bodies, at least one dynamic.

`id = "sha256:" + sha256(canonical JSON of kind/id/attrs/children)`; provenance is not part of the id, so prompts that describe the same physics share it.

## Mechanics

Velocity Verlet with step `dt` up to `t_end`:

```
x' = x + v·dt + a(x, v)·dt²/2
v' = v + (a(x, v) + a(x', v*))·dt/2
```

with `v* = v + a(x, v)·dt`. Forces: gravity; buoyancy `ρ_f·V_sub·|g|` with the exact submerged volume of a sphere (spherical cap) or an axis-aligned box; drag `(½ρ_f·C_d·A·|v| + 6πμr)·v`, scaled by the submerged fraction; springs `k(|d|−L)` plus damping on the relative velocity. A body resting on a static plane gets the normal support force and, unless it is a sphere, Coulomb friction with `μ = √(μ_a·μ_b)` (static when at rest, kinetic when sliding). Rods are holonomic constraints projected on position and velocity after each step. Impacts are then resolved: penetration is removed and the normal velocity reflected with `e = √(e_a·e_b)`.

`Water.Verlet.run_exact` proves that under a uniform field the integrator matches the closed form `x₀ + v₀t + ½at²`, `v₀ + at` at every step for any `dt`.

## Blueprint

```xml
<universe id engine units axes>
  <read>prompt</read>
  <tree> fields, bodies (shape, material), joints with read.* and assumed </tree>
  <mechanics integrator dt t_end steps/>
  <observe energy.start energy.end>
    <body id position velocity z_max t_z_max first_contact.* period? submerged?/>
    <contact t a b speed/>
  </observe>
  <unread>words</unread>
</universe>
```

`period` is measured from successive zero crossings of the velocity along a rod or spring; `submerged` is the final submerged volume fraction.

## Scratchpad (`.blue`)

UTF-8, one verb per line, each line ending in `\n`. JSON values are compact (`json.dumps(…, separators=(",", ":"))`).

```
read   "<text>"                      reset to an empty universe whose read.text is <text>
make   <kind> <id> [<parent>]        first make is the root; parent defaults to the root
set    <id>.<attr> <json> "<words>"  attrs[attr] = json, read[attr] = words
assume <id>.<attr> <json>            attrs[attr] = json, attr ∈ assumed
fix    <id>.<attr> <json>            attrs[attr] = json, neither read nor assumed
drop   <id>                          remove the node and its children
unread "<word>"                      a word the reader could not use
write  tree=<tree id> log=sha256:<sha256 of the file bytes before this line>
```

Nodes are found by id in preorder, and `<id>.<attr>` is split at the last dot. `water/blue.py` `think` writes a tree as `make` followed by `set`/`assume`/`fix` for each attribute, in preorder. Replaying those lines gives back the same tree, provenance included.

A file is valid when every `write` matches the replayed tree and the lines above it, and each committed tree passes `validate`. `Water.Blue.append_keeps_commits` proves that what the write after line `i` commits, `(H (log.take i), foldl step s₀ (log.take i))`, does not change when lines are appended, for any `H` and `step`. `Water.Blue.replay` (the `water-blue` executable) is a second replayer, and CI requires it to give the same tree as `water/blue.py` at every `write`.
