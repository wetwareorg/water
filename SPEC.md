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

## Flow

`water flow TEXT GOAL` reads TEXT into the TYPE 1 tree, reads GOAL into `(observable, mode, target?, control?, bounds?)`, and searches the control for the best universe.

| observable | observation | control | rewrite |
|-|-|-|-|
| `range` | `first_contact.range` as a distance, with the ground (or stopping displacement along a plane if resting and `|v| ≤ 1e-3`) | `angle` | direction of `velocity` in its vertical plane, speed kept |
| `z_max` | `z_max` | `speed` | magnitude of `velocity`, direction kept |
| `speed` | `first_contact.speed` | `height` | height of `position` above the ground |
| `t` | `first_contact.t`, with the ground | `length` | `length` of the body's rod |
| `period` | `period` | `stiffness` | `k` of the body's spring |
| | | `mass` | `mass` |

Each rewrite is recorded as `read.<attr>="steer: GOAL"`. The default bounds are 0–90° for `angle`, and `x₀/10` to `10·x₀` otherwise, searched in `log x`. The flow evaluates the start and a grid of 9 points. For a target it then uses Illinois false position in every bracket where the sign changes; the root nearest the start is the result, and the others are listed in `alternatives`. For `max`/`min` it uses golden-section search around the best grid point. At most 64 universes are simulated.

```xml
<flow runtime="type2" type1 body observe mode target? control unit bounds start result observed reached? alternatives? thoughts read.*>
  <steer>goal</steer>
  <think i control-name="value" observed="value|none" universe="sha256:…"/>
  <unread>words</unread>
</flow>
```

`<flow>` is appended to the `<universe>` of the chosen tree. `type1` is the id of the unsteered tree.
