"""Words the reader knows: nouns, materials, places, media, units."""

G0 = 9.80665

# noun -> shape type of a dynamic body
BODY_NOUNS = {
    "ball": "sphere", "sphere": "sphere", "marble": "sphere", "bob": "sphere", "stone": "sphere", "rock": "sphere",
    "cannonball": "sphere", "bullet": "sphere", "apple": "sphere", "pebble": "sphere", "bead": "sphere",
    "block": "box", "box": "box", "cube": "box", "crate": "box", "brick": "box", "puck": "box", "cart": "box",
    "particle": "point", "point": "point",
}
PLURALS = {"balls": "ball", "spheres": "sphere", "marbles": "marble", "bobs": "bob", "stones": "stone", "rocks": "rock",
           "cannonballs": "cannonball", "bullets": "bullet", "apples": "apple", "pebbles": "pebble", "beads": "bead",
           "blocks": "block", "boxes": "box", "cubes": "cube", "crates": "crate", "bricks": "brick", "pucks": "puck",
           "carts": "cart", "particles": "particle", "points": "point", "walls": "wall"}

GROUND_NOUNS = {"floor", "ground", "table", "surface", "track", "rink", "seabed", "bottom", "road", "pavement"}
ANCHOR_NOUNS = {"ceiling", "pivot", "hook", "wall", "support", "beam"}
INCLINE_NOUNS = {"incline", "ramp", "slope", "hill"}
ROD_NOUNS = {"rod", "string", "rope", "thread", "cord", "wire"}

# name: (density kg/m^3, restitution, friction)
MATERIALS = {
    "steel": (7850.0, 0.8, 0.6), "iron": (7870.0, 0.7, 0.6), "lead": (11340.0, 0.2, 0.7),
    "aluminium": (2700.0, 0.7, 0.5), "gold": (19300.0, 0.4, 0.5), "glass": (2500.0, 0.9, 0.4),
    "rubber": (1100.0, 0.85, 0.9), "wood": (600.0, 0.5, 0.4), "cork": (240.0, 0.5, 0.5),
    "plastic": (950.0, 0.7, 0.35), "foam": (50.0, 0.3, 0.8), "ice": (917.0, 0.3, 0.03),
    "stone": (2600.0, 0.5, 0.6), "concrete": (2400.0, 0.7, 0.7), "clay": (1800.0, 0.05, 0.8),
    "brass": (8500.0, 0.7, 0.45), "copper": (8960.0, 0.6, 0.5), "tungsten": (19250.0, 0.7, 0.45),
    "titanium": (4500.0, 0.75, 0.45), "sand": (1600.0, 0.1, 0.65),
}
MATERIAL_WORDS = {"steel": "steel", "iron": "iron", "lead": "lead", "leaden": "lead", "aluminium": "aluminium",
                  "aluminum": "aluminium", "gold": "gold", "golden": "gold", "glass": "glass", "rubber": "rubber",
                  "wood": "wood", "wooden": "wood", "cork": "cork", "plastic": "plastic", "foam": "foam", "ice": "ice",
                  "icy": "ice", "stone": "stone", "concrete": "concrete", "clay": "clay",
                  "brass": "brass", "copper": "copper", "tungsten": "tungsten", "titanium": "titanium",
                  "sand": "sand", "sandy": "sand"}
DEFAULT_MATERIAL = "plastic"
DEFAULT_GROUND = "concrete"

# place: gravity magnitude, m/s^2
PLACES = {"earth": G0, "moon": 1.62, "mars": 3.71, "jupiter": 24.79, "venus": 8.87, "mercury": 3.70, "titan": 1.352,
          "space": 0.0, "orbit": 0.0}

# medium: (density kg/m^3, dynamic viscosity Pa s)
MEDIA = {"air": (1.225, 1.81e-5), "water": (997.0, 8.9e-4), "seawater": (1025.0, 1.08e-3), "oil": (900.0, 0.1),
         "honey": (1420.0, 10.0), "glycerine": (1260.0, 1.41)}
MEDIUM_WORDS = {"air": "air", "water": "water", "sea": "seawater", "ocean": "seawater", "seawater": "seawater",
                "pool": "water", "lake": "water", "pond": "water", "river": "water", "oil": "oil", "honey": "honey",
                "glycerine": "glycerine", "glycerin": "glycerine"}
BODY_OF_WATER = {"pool", "lake", "pond", "river", "sea", "ocean"}

NUMBER_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "twenty": 20, "hundred": 100, "half": 0.5, "pair": 2}

# unit text -> (dimension, SI factor); longest match wins
UNITS = {
    "kg": ("mass", 1.0), "kilogram": ("mass", 1.0), "kilograms": ("mass", 1.0), "g": ("mass", 1e-3),
    "gram": ("mass", 1e-3), "grams": ("mass", 1e-3), "tonne": ("mass", 1e3), "tonnes": ("mass", 1e3),
    "m": ("length", 1.0), "meter": ("length", 1.0), "meters": ("length", 1.0), "metre": ("length", 1.0),
    "metres": ("length", 1.0), "cm": ("length", 1e-2), "mm": ("length", 1e-3), "km": ("length", 1e3),
    "m/s": ("speed", 1.0), "km/h": ("speed", 1 / 3.6), "kph": ("speed", 1 / 3.6), "mph": ("speed", 0.44704),
    "cm/s": ("speed", 1e-2), "m/s^2": ("accel", 1.0), "m/s2": ("accel", 1.0), "m/s²": ("accel", 1.0),
    "s": ("time", 1.0), "sec": ("time", 1.0), "second": ("time", 1.0), "seconds": ("time", 1.0), "ms": ("time", 1e-3),
    "minute": ("time", 60.0), "minutes": ("time", 60.0),
    "degrees": ("angle", 1.0), "degree": ("angle", 1.0), "deg": ("angle", 1.0), "°": ("angle", 1.0),
    "rad": ("angle", 57.29577951308232), "radians": ("angle", 57.29577951308232),
    "n/m": ("stiffness", 1.0), "kn/m": ("stiffness", 1e3), "n/cm": ("stiffness", 100.0),
    "ns/m": ("damping", 1.0), "n·s/m": ("damping", 1.0), "kg/s": ("damping", 1.0),
    "kg/m^3": ("density", 1.0), "kg/m3": ("density", 1.0), "kg/m³": ("density", 1.0), "g/cm^3": ("density", 1e3),
    "g/cm3": ("density", 1e3), "g/cm³": ("density", 1e3),
}
