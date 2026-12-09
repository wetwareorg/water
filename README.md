# water

The cybernetic physics engine of Wetware.

```
PHYSICS engine ~ Primitives {
  READ natural_language;
  WRITE ObjectTree(MECHANICS);
  =return <universe>BLUEPRINT</universe>
}
```

```sh
pip install -e .
water imagine "A 2 kg steel ball is dropped from 10 m onto a wooden floor."
```

```xml
<universe id="sha256:…" engine="water/0" units="SI" axes="z-up">
  <read>A 2 kg steel ball is dropped from 10 m onto a wooden floor.</read>
  <tree>
    <field id="gravity" type="gravity" g="0 0 -9.80665" assumed="g"/>
    <body id="ground" name="ground" static="true" … read.name="floor">…</body>
    <body id="ball" name="ball" mass="2" static="false" position="0 0 10" velocity="0 0 0" read.mass="2 kg" read.position="from 10 m" assumed="velocity">
      <shape id="ball.shape" type="sphere" radius="0.039327" read.type="ball" assumed="radius"/>
      <material id="ball.material" name="steel" density="7850" restitution="0.8" friction="0.6" read.name="steel ball" …/>
    </body>
  </tree>
  <mechanics integrator="velocity-verlet" dt="0.001" t_end="5.3" steps="5300" assumed="dt t_end"/>
  <observe energy.start="196.133" energy.end="5.78338">
    <body id="ball" … first_contact.t="1.426" first_contact.speed="13.9794"/>
    <contact t="1.426" a="ball" b="ground" speed="13.9794"/>
    …
  </observe>
  <unread></unread>
</universe>
```

Every value in the tree is either **read** (with the words it came from, `read.*`) or **assumed** (a default, listed in `assumed`). Words the reader could not use are returned in `<unread>`, never dropped.

| | |
|-|-|
| `water/read.py` | READ: deterministic, rule-based natural language → tree |
| `water/tree.py` | ObjectTree(MECHANICS): nodes, validation, canonical `sha256` id |
| `water/mechanics.py` | Velocity Verlet: gravity, contacts with restitution and friction, springs, rods, buoyancy, drag |
| `water/blueprint.py` | `<universe>BLUEPRINT</universe>` |
| `water/verse.py` | The same universe as a [Verse](https://github.com/verselang/book) module |
| `lean/` | Lean 4: an independent checker of the tree rules, and a proof that the integrator is exact under uniform gravity |
| `examples/` | Prompts with their `tree.json`, `universe.xml` and `universe.verse` |
| `SPEC.md` | Tree grammar, units, integrator and blueprint format |

```sh
water imagine "…" --out DIR             # also writes prompt.txt, tree.json, universe.xml, universe.verse
water imagine "…" --trace t.csv --every 10
water check DIR/tree.json               # python validator
lean/.lake/build/bin/water-check DIR/tree.json   # lean validator (cd lean && lake build)
python -m unittest                      # tests; set WATER_CHECK / VERSE_BOOK to include lean and verse checks
```

Regenerate the examples after changing the engine:

```sh
for d in examples/*/; do water imagine "$(cat "$d/prompt.txt")" --out "$d" > /dev/null; done
```

## Limits

- The reader is rule-based. It knows balls, blocks, particles, pendulums, springs, ramps, floors and walls, fluids, materials, planets and SI or common units; anything else ends up in `<unread>`.
- Bodies do not rotate. Boxes are axis-aligned, and only sphere–sphere and body–plane contacts are resolved.
- The Verse output is lexed with the verselang/book lexer in CI but not compiled; Epic's compiler is not publicly available.
