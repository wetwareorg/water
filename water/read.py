"""READ natural_language -> ObjectTree(MECHANICS).

A deterministic, rule-based reader. Every attribute it writes is either `read`
(with the words it came from) or `assumed` (a default). Words it could not use
are returned in `unread`, so nothing is silently dropped.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from . import lexicon as L
from .tree import ENGINE, Node

STOP = set("""a an the of is are was were be been being it its with from at on in into onto to and by then that which what
how does do did take takes each other after for made has have as off there this they them their will until when while
s so its also both just where who can could would should if than very per its whose one another same identical some
let go""".split())
ADJ = set("""small large big tiny heavy light solid hollow identical red blue green yellow black white round square
uniform smooth rough perfectly simple""".split())
BREAK = set("""and with from at on to into onto by of is are was were hits hit collides strikes moving moves thrown dropped
launched released hangs hanging attached connected rests resting sits lies toward towards against while whereas but then""".split())
VERB_DROP = {"dropped", "drop", "drops", "falls", "fall", "falling", "released", "release", "releases", "let"}
VERB_THROW = {"thrown", "throw", "throws", "launched", "launch", "launches", "fired", "fire", "fires", "kicked", "kick",
              "kicks", "shot", "shoot", "shoots", "projected", "tossed", "toss", "tosses", "hurled", "hurl", "hurls"}
VERB_MOVE = {"rolls", "roll", "rolling", "slides", "slide", "sliding", "moving", "moves", "move", "travelling",
             "traveling", "travels", "glides", "gliding", "pushed", "shoved", "approaching"}
VERB_COLLIDE = {"collide", "collides", "colliding", "collision", "hits", "hit", "strikes", "strike", "head-on", "towards",
                "toward", "approach", "approaches", "crash", "crashes", "meets"}
VERB_HANG = {"hangs", "hang", "hanging", "suspended", "swings", "swing", "swinging"}
VERB_FLOAT = {"floats", "float", "floating", "placed", "lowered", "bobbing"}
SUBMERGED = {"submerged", "underwater", "immersed", "sunk"}
DIR_UP = {"up", "upward", "upwards", "vertically", "straight"}
DIR_DOWN = {"down", "downward", "downwards"}
DIR_SIDE = {"horizontally", "sideways", "horizontal"}
ELASTIC = {"elastic", "elastically", "bouncy"}
INELASTIC = {"inelastic", "inelastically", "stick", "sticks", "together"}
FRICTIONLESS = {"frictionless", "smooth", "slippery"}
KNOWN = (VERB_DROP | VERB_THROW | VERB_MOVE | VERB_COLLIDE | VERB_HANG | VERB_FLOAT | SUBMERGED | DIR_UP | DIR_DOWN
         | DIR_SIDE | ELASTIC | INELASTIC | FRICTIONLESS | ADJ - {"hollow"}
         | {"pendulum", "spring", "rest", "gravity", "resistance", "drag", "zero", "weightless", "zero-g", "bounces",
            "bounce", "bouncing", "lands", "land", "ground", "radius", "diameter", "side", "edge", "wide", "height",
            "high", "above", "long", "length", "apart", "away", "separated", "distance", "between", "deep", "depth",
            "stretched", "compressed", "displaced", "pulled", "extended", "natural", "angle", "speed", "velocity",
            "stiffness", "constant", "damping", "density", "simulate", "over", "during", "k", "g", "mass", "weighing",
            "weighs", "below", "beneath", "vertical", "outer", "planet", "surface", "upon", "through", "attached", "connected", "joined",
            "tied", "released", "initially", "starts", "start", "begins", "ends", "end"})

UNIT_RE = "|".join(re.escape(u) for u in sorted(L.UNITS, key=len, reverse=True))
TOKEN_RE = re.compile(rf"(?P<num>(?<![a-z0-9.])-?(?:\d+(?:\.\d+)?(?:e[-+]?\d+)?|\.\d+))\s*(?P<unit>(?:{UNIT_RE})(?![a-z0-9]))?"
                      rf"|(?P<word>[a-z][a-z'\-]*)|(?P<punct>[.;!?])")
UNIT_AT = re.compile(rf"(?:{UNIT_RE})(?![a-z0-9])")


@dataclass
class Tok:
    t: str
    text: str
    v: float = 0.0
    dim: str = ""
    used: bool = False


@dataclass
class Thing:
    noun: str
    shape: str
    count: int = 1
    attrs: dict = field(default_factory=dict)  # name -> (value, words)


@dataclass
class Scene:
    things: list = field(default_factory=list)
    orphans: list = field(default_factory=list)
    gravity: tuple | None = None
    medium: tuple | None = None  # (name, words)
    surface: bool = False
    ground: dict | None = None
    incline: dict | None = None
    anchor: str | None = None
    pendulum: dict | None = None
    springs: list = field(default_factory=list)
    flags: dict = field(default_factory=dict)  # verb/adjective -> words
    t_end: tuple | None = None
    sep: tuple | None = None
    wall_sep: tuple | None = None
    depth: tuple | None = None
    accel: tuple | None = None
    anchor_material: tuple | None = None
    anchor_frictionless: str | None = None
    incline_frictionless: str | None = None
    ground_frictionless: str | None = None
    anchor_restitution: tuple | None = None
    ground_restitution: tuple | None = None
    dt: tuple | None = None
    medium_density: tuple | None = None
    two_walls: bool = False


def tokenize(text: str) -> list[list[Tok]]:
    s = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text.lower()).replace("°", " degrees ").replace("=", " ").replace("–", "-").replace("−", "-").replace(",", " ")
    sentences, cur = [], []
    pos = 0
    while m := TOKEN_RE.search(s, pos):
        pos = m.end()
        if m.group("num"):
            v = float(m.group("num"))
            unit = m.group("unit")
            if unit:
                dim, f = L.UNITS[unit]
                cur.append(Tok("qty", m.group(0).strip(), v * f, dim))
            else:
                cur.append(Tok("num", m.group(0).strip(), v))
        elif m.group("word"):
            w = m.group("word")
            if w in L.UNITS and cur and (cur[-1].t == "num" and not cur[-1].text[0].isdigit()
                                                        or cur[-1].t == "word" and cur[-1].text == "one"):
                n = cur.pop()
                um = UNIT_AT.match(s, m.start())
                if um:
                    w, pos = um.group(0), um.end()
                dim, f = L.UNITS[w]
                cur.append(Tok("qty", f"{n.text} {w}", (n.v if n.t == "num" else 1.0) * f, dim))
            elif w in L.NUMBER_WORDS and w not in ("one",):
                cur.append(Tok("num", w, float(L.NUMBER_WORDS[w])))
            else:
                cur.append(Tok("word", w))
        else:
            if cur:
                sentences.append(cur)
            cur = []
    if cur:
        sentences.append(cur)
    return sentences

PAIR_WORDS = {"between", "connects", "connected", "connecting", "joins", "joined", "joining", "links", "linked"}
LAUNCH_WORDS = {"launched", "launches", "launch", "thrown", "throws", "throw", "tossed", "tosses", "fired", "fires",
                "kicked", "kicks", "shot", "shoots", "projected", "elevation", "horizontal", "horizontally"}


def _words(toks, i, back, ahead=0):
    lo, hi = max(0, i - back), min(len(toks), i + ahead + 1)
    return [t.text for t in toks[lo:hi] if t.t == "word" and t is not toks[i]]


def _ahead_noun(toks, i, nouns, span=3):
    """Index of a noun in `nouns` reachable from i without crossing a BREAK word."""
    for j in range(i + 1, min(len(toks), i + 1 + span + 1)):
        t = toks[j]
        if t.t == "word":
            w = L.PLURALS.get(t.text, t.text)
            if w in nouns:
                return j
            if t.text in BREAK:
                return None
    return None


def _mark(toks, words):
    for t in toks:
        if t.t == "word" and t.text in words:
            t.used = True


def read(text: str) -> tuple[Node, list[str]]:
    sc = Scene()
    sentences = tokenize(text)
    allwords = {t.text for s in sentences for t in s if t.t == "word"}
    for toks in sentences:
        _read_sentence(sc, toks, allwords)
    unread = []
    for toks in sentences:
        for t in toks:
            if not t.used and t.text not in STOP and t.text not in unread and (t.t != "word" or t.text not in KNOWN):
                unread.append(t.text)
    return build(sc, text), unread


def _read_sentence(sc: Scene, toks: list[Tok], allwords: set):
    noun_at = {}  # token index -> Thing created there
    last = lambda: sc.things[-1] if sc.things else None  # noqa: E731

    def give(thing, key, value, words):
        if thing is None:
            sc.orphans.append((key, value, words))
        else:
            thing.attrs.setdefault(key, (value, words))

    # pass 1: nouns, places, media, flags
    for i, t in enumerate(toks):
        if t.t != "word":
            continue
        w = t.text
        base = L.PLURALS.get(w, w)
        nxt = toks[i + 1].text if i + 1 < len(toks) else ""
        prev = _words(toks, i, 2)
        if base in L.BODY_NOUNS and not (base in L.MATERIAL_WORDS and _ahead_noun(toks, i, set(L.BODY_NOUNS) | L.GROUND_NOUNS | L.INCLINE_NOUNS | L.ANCHOR_NOUNS, 1) is not None):
            count = 1
            for j in range(i - 1, max(-1, i - 4), -1):
                if toks[j].t == "num" and not (j + 1 < len(toks) and toks[j + 1].t == "qty" and False):
                    count = max(1, int(toks[j].v))
                    toks[j].used = True
                    break
                if toks[j].t == "word" and toks[j].text in BREAK:
                    break
            ref = next((th for th in reversed(sc.things) if th.noun == base), None) if prev[-1:] == ["the"] else None
            if ref is not None:
                noun_at[i] = ref
                t.used = True
                continue
            if w in L.PLURALS and count == 1:
                count = 2
            th = Thing(base, L.BODY_NOUNS[base], count)
            for key, value, words in sc.orphans:
                th.attrs.setdefault(key, (value, words))
            sc.orphans.clear()
            sc.things.append(th)
            noun_at[i] = th
            t.used = True
        elif w == "surface" and allwords & (set(L.MEDIUM_WORDS) - {"air"}):
            sc.surface = True
            t.used = True
        elif w in L.GROUND_NOUNS:
            sc.ground = sc.ground or {"words": w}
            t.used = True
        elif w in L.ANCHOR_NOUNS or w == "walls":
            sc.anchor = "wall" if w == "walls" else w
            if w == "walls":
                sc.two_walls = True
                for j in range(i - 1, max(-1, i - 4), -1):
                    if toks[j].t == "num" and toks[j].v == 2:
                        toks[j].used = True
                        break
                    if toks[j].t == "word" and toks[j].text in BREAK:
                        break
            t.used = True
        elif w in L.INCLINE_NOUNS:
            sc.incline = sc.incline or {"words": w}
            t.used = True
        elif w in L.ROD_NOUNS or w == "pendulum":
            sc.pendulum = sc.pendulum or {"words": w}
            t.used = True
        elif w == "spring" or w == "springs":
            if not sc.springs or w == "springs" or set(prev) & {"another", "second"}:
                sc.springs.append({"words": w})
            t.used = True
        elif w in L.PLACES and (set(prev) & {"on", "in", "at", "outer", "orbiting"} or w in ("earth", "moon", "mars")):
            sc.gravity = (L.PLACES[w], " ".join(prev[-2:] + [w]))
            t.used = True
        elif w in ("weightless", "zero-g") or (w == "gravity" and i > 0 and toks[i - 1].text in ("zero", "0", "no")):
            sc.gravity = (0.0, w if w != "gravity" else f"{toks[i - 1].text} gravity")
            t.used = True
            if w == "gravity":
                toks[i - 1].used = True
        elif w in L.MEDIUM_WORDS and nxt in ("resistance", "drag") and set(prev) & {"without", "no", "ignoring", "neglecting", "ignore", "neglect"}:
            for k in range(max(0, i - 2), i + 2):
                if toks[k].t == "word" and toks[k].text in set(prev) | {w, nxt}:
                    toks[k].used = True
            if L.MEDIUM_WORDS[w] == "air":
                sc.flags["no_air"] = w
                if sc.medium and sc.medium[0] == "air":
                    sc.medium = None
        elif w in L.MEDIUM_WORDS and L.MEDIUM_WORDS[w] == "air" and "no_air" in sc.flags:
            t.used = True
        elif w in L.MEDIUM_WORDS and (w != "air" or nxt in ("resistance", "drag") or set(prev) & {"in", "through"}):
            name = L.MEDIUM_WORDS[w]
            pool_of = prev[-1:] == ["of"] and sc.medium and sc.medium[1].split()[-1] in L.BODY_OF_WATER
            if pool_of or not (sc.medium and sc.medium[0] not in ("air", name)):
                sc.medium = (name, " ".join(prev[-1:] + [w]))
                if name == "air":
                    pass
                elif w in L.BODY_OF_WATER or set(prev) & {"into", "onto", "on", "surface", "above", "over"} or allwords & (VERB_FLOAT | SUBMERGED):
                    sc.surface = True
                t.used = True
        for group, name in ((VERB_DROP, "drop"), (VERB_THROW, "throw"), (VERB_MOVE, "move"), (VERB_COLLIDE, "collide"),
                            (VERB_HANG, "hang"), (VERB_FLOAT, "float"), (SUBMERGED, "submerged"), (DIR_UP, "up"),
                            (DIR_DOWN, "down"), (DIR_SIDE, "side"), (ELASTIC, "elastic"), (INELASTIC, "inelastic"),
                            (FRICTIONLESS, "frictionless")):
            if w in group:
                if name == "collide" and _ahead_noun(toks, i, L.ANCHOR_NOUNS | L.GROUND_NOUNS | L.INCLINE_NOUNS) is not None:
                    t.used = True
                    continue
                if name == "frictionless" and _ahead_noun(toks, i, L.ANCHOR_NOUNS, span=1) is not None:
                    sc.anchor_frictionless = w
                    t.used = True
                    continue
                if name == "frictionless" and _ahead_noun(toks, i, L.INCLINE_NOUNS, span=1) is not None:
                    sc.incline_frictionless = w
                    t.used = True
                    continue
                if name == "frictionless" and _ahead_noun(toks, i, L.GROUND_NOUNS, span=1) is not None:
                    sc.ground_frictionless = w
                    t.used = True
                    continue
                if name in ("elastic", "inelastic") and _ahead_noun(toks, i, L.ANCHOR_NOUNS, span=1) is not None:
                    sc.anchor_restitution = (1.0 if name == "elastic" else 0.0, w)
                    t.used = True
                    continue
                if name in ("elastic", "inelastic") and _ahead_noun(toks, i, L.GROUND_NOUNS, span=1) is not None:
                    sc.ground_restitution = (1.0 if name == "elastic" else 0.0, w)
                    t.used = True
                    continue
                if name == "inelastic" and w == "together" and "stick" not in allwords and "sticks" not in allwords:
                    continue
                if name == "up" and w == "straight" and nxt not in ("up", "upward", "upwards"):
                    continue
                if name == "up" and w == "vertically" and nxt in DIR_DOWN:
                    t.used = True
                    continue
                if name == "side" and _ahead_noun(toks, i, {"spring", "springs"}, span=1) is not None:
                    t.used = True
                    continue
                sc.flags.setdefault(name, w)
                if name == "up" and _ahead_noun(toks, i, L.INCLINE_NOUNS, span=2) is not None:
                    give(last(), "dir", "upslope", w)
                elif name in ("up", "down", "side"):
                    give(last(), "dir", name, f"{prev[-1]} {w}" if name == "down" and prev[-1:] in (["straight"], ["vertically"]) else w)
                if name == "submerged":
                    give(last(), "submerged", True, w)
                t.used = True
        if w == "rest" and "at" in prev and nxt == "length":
            sc.flags.setdefault("at_rest_length", " ".join(prev[prev.index("at"):] + [w, nxt]))
            t.used = True
        elif w == "rest" and "at" in prev or w == "rests":
            give(last(), "speed", 0.0, "at rest" if w == "rest" else w)
            t.used = True

    # pass 1b: material words
    for i, t in enumerate(toks):
        if t.t != "word" or t.text not in L.MATERIAL_WORDS:
            continue
        mat = L.MATERIAL_WORDS[t.text]
        j = _ahead_noun(toks, i, set(L.BODY_NOUNS) | L.GROUND_NOUNS | L.INCLINE_NOUNS | L.ANCHOR_NOUNS)
        if j is not None and j != i:
            target = L.PLURALS.get(toks[j].text, toks[j].text)
            if target in L.ANCHOR_NOUNS:
                sc.anchor_material = (mat, f"{t.text} {toks[j].text}")
            elif target in L.GROUND_NOUNS and sc.ground is None:
                continue
            elif target in L.GROUND_NOUNS:
                sc.ground["material"] = (mat, f"{t.text} {toks[j].text}")
            elif target in L.INCLINE_NOUNS:
                sc.incline["material"] = (mat, f"{t.text} {toks[j].text}")
            elif j in noun_at:
                noun_at[j].attrs.setdefault("material", (mat, f"{t.text} {toks[j].text}"))
            t.used = True
        elif i in noun_at:
            continue
        elif "on" in _words(toks, i, 2) and sc.ground is None and t.text in ("ice", "concrete", "wood"):
            sc.ground = {"words": t.text, "material": (mat, f"on {t.text}")}
            t.used = True
        elif sc.things:
            prv = [k for k in noun_at if k < i]
            (noun_at[max(prv)] if prv else sc.things[-1]).attrs.setdefault("material", (mat, t.text))
            t.used = True

    said = {x.text for x in toks if x.t == "word"}
    if {"spring", "springs"} & said:
        at = min(k for k, x in enumerate(toks) if x.t == "word" and x.text in ("spring", "springs"))
        before = [k for k in noun_at if k < at]
        ends = noun_at.values() if said & PAIR_WORDS or not before else [noun_at[max(before)]]
        for th in ends:
            th.attrs.setdefault("spring", (True, None))

    # pass 2: quantities
    for i, t in enumerate(toks):
        if t.t != "qty":
            continue
        near = set(_words(toks, i, 3, 1))
        before = set(_words(toks, i, 3))
        j = _ahead_noun(toks, i, set(L.BODY_NOUNS))
        if j is not None and j not in noun_at and toks[j].text in L.MATERIAL_WORDS:
            j = _ahead_noun(toks, j, set(L.BODY_NOUNS), 1)
        nxt_thing = noun_at.get(j) if j is not None else None
        prv = [k for k in noun_at if k < i]
        prev_thing = noun_at[max(prv)] if prv else None
        if nxt_thing is not None and prev_thing is not None and any(
                x.t == "word" and x.text in BREAK for x in toks[i + 1:j]):
            nxt_thing = None
        owner = nxt_thing or prev_thing or last()
        t.used = True
        if t.dim == "mass":
            give(owner, "mass", t.v, t.text)
        elif t.dim == "length":
            joint_near = set(_words(toks, i, 4, 2)) & (L.ROD_NOUNS | {"pendulum", "spring", "springs"})
            if "radius" in near:
                give(owner, "radius", t.v, t.text + " radius")
            elif "diameter" in near:
                give(owner, "radius", t.v / 2, t.text + " diameter")
            elif near & {"side", "edge", "wide", "sides"}:
                give(owner, "edge", t.v, t.text + " side")
            elif (before & {"from", "height", "high", "above"} or near & {"high", "above"}) and not set(_words(toks, i, 0, 1)) & {"away", "apart"} \
                    and _ahead_noun(toks, i, L.ROD_NOUNS | {"pendulum", "spring", "springs"}) is None:
                below = i + 1 < len(toks) and toks[i + 1].text in {"below", "beneath", "under"}
                words = " ".join(_words(toks, i, 2)[-1:] + [t.text] + ([toks[i + 1].text] if below else []))
                who = prev_thing or nxt_thing or last()
                if prv and "onto" in _words(toks, max(prv), 2):
                    sub = [k for k in prv if k < max(prv) and noun_at[k] is not prev_thing]
                    who = noun_at[max(sub)] if sub else who
                give(who, "height", -t.v if below else t.v, words)
                if below:
                    toks[i + 1].used = True
                    sc.surface = True
            elif near & {"deep", "depth"}:
                sc.depth = (t.v, t.text + " deep")
            elif near & {"apart", "away", "separated", "distance", "between"}:
                if {"wall", "walls"} & set(_words(toks, i, 3, 2)):
                    sc.wall_sep = (t.v, t.text + (" apart" if "apart" in near else " away"))
                else:
                    sc.sep = (t.v, t.text + " apart")
            elif before & {"stretched", "compressed", "displaced", "pulled", "extended"}:
                key = "compress" if "compressed" in before else "stretch"
                target = sc.springs[-1] if sc.springs else (sc.pendulum if sc.pendulum else None)
                if target is not None:
                    to = i > 0 and toks[i - 1].text == "to"
                    target[key + "_to" if to else key] = (t.v, " ".join(_words(toks, i, 1) + [t.text]))
                else:
                    t.used = False
            elif joint_near or near & {"long", "length"}:
                if sc.springs and ("spring" in joint_near or "springs" in joint_near or not sc.pendulum):
                    sc.springs[-1].setdefault("length", (t.v, t.text))
                elif sc.pendulum is not None:
                    sc.pendulum.setdefault("length", (t.v, t.text))
                else:
                    t.used = False
            elif nxt_thing is not None:
                key = "radius" if nxt_thing.shape == "sphere" else "edge"
                nxt_thing.attrs.setdefault(key, (t.v / 2 if key == "radius" else t.v, f"{t.text} {nxt_thing.noun}"))
            else:
                t.used = False
        elif t.dim == "speed" and {"hits", "hit", "lands", "strikes", "reaches"} & set(_words(toks, i, 4)) \
                and L.GROUND_NOUNS & set(_words(toks, i, 3)):
            t.used = False
        elif t.dim == "speed":
            k = max(prv) if prv else None
            if owner is prev_thing and k is not None and set(_words(toks, k, 2)) & {"toward", "towards", "against"} \
                    and not set(_words(toks, i, i - k - 1)) & {"moving", "rolling", "sliding", "travelling", "traveling"}:
                earlier = [noun_at[x] for x in prv if x < k and "speed" not in noun_at[x].attrs]
                owner = earlier[-1] if earlier else owner
            here = list({id(noun_at[x]): noun_at[x] for x in sorted(noun_at)}.values())
            listed = any(0 <= a and b < len(toks) and toks[a + 1].text == "and" and toks[b].t == "qty"
                         and toks[b].dim == "speed" for a, b in ((i - 2, i), (i, i + 2)))
            if ("respectively" in {x.text for x in toks} or listed) and (len(here) >= 2 or any(th.count > 1 for th in here)):
                owner = next((th for th in here if "speed" not in th.attrs), owner)
                for x in toks:
                    if x.text == "respectively":
                        x.used = True
                if owner is not None and owner.count > 1 and "speed" in owner.attrs:
                    owner.attrs.setdefault("speeds", [owner.attrs["speed"]]).append((t.v, t.text))
            elif owner is not None and "speed" in owner.attrs and len(sc.things) >= 2:
                owner = next((th for th in sc.things if "speed" not in th.attrs), owner)
            give(owner, "speed", t.v, t.text)
            if "each" in _words(toks, i, 0, 1):
                sc.flags["each"] = "each"
                shared = [noun_at[k] for k in sorted(noun_at) if k < i] or list(noun_at.values())
                for th in {id(x): x for x in shared}.values():
                    give(th, "speed", t.v, t.text)
        elif t.dim == "angle":
            launched = set(_words(toks, i, 6)) & LAUNCH_WORDS or "angle" in near and set(_words(toks, i, i)) & LAUNCH_WORDS
            terrain = _ahead_noun(toks, i, L.INCLINE_NOUNS, span=1) is not None or (
                bool(near & (L.INCLINE_NOUNS | {"inclined", "slope"})) and not launched)
            if terrain or (sc.incline is not None and "angle" not in sc.incline
                           and not launched and sc.pendulum is None):
                sc.incline = sc.incline or {"words": "incline"}
                sc.incline["angle"] = (t.v, t.text)
            elif launched:
                give(owner, "angle", t.v, t.text)
            elif sc.pendulum is not None:
                sc.pendulum.setdefault("angle", (t.v, t.text))
            elif _ahead_noun(toks, i, L.INCLINE_NOUNS) is not None:
                sc.incline = sc.incline or {"words": "incline"}
                sc.incline["angle"] = (t.v, t.text)
            else:
                give(owner, "angle", t.v, t.text)
        elif t.dim == "time":
            near = [k for k in range(max(0, i - 3), min(len(toks), i + 3))
                    if toks[k].t == "word" and not toks[k].used and toks[k].text in ("step", "timestep", "time-step", "dt")]
            if near:
                sc.dt = (t.v, f"{t.text} {toks[near[0]].text}")
                for k in near:
                    toks[k].used = True
                    if k > 0 and toks[k - 1].text == "time":
                        toks[k - 1].used = True
            else:
                sc.t_end = (t.v, " ".join(_words(toks, i, 1) + [t.text]))
        elif t.dim == "stiffness":
            if not sc.springs:
                sc.springs.append({"words": "spring"})
            sc.springs[-1]["stiffness"] = (t.v, t.text)
        elif t.dim == "damping":
            if sc.springs:
                sc.springs[-1]["damping"] = (t.v, t.text)
            else:
                t.used = False
        elif t.dim == "density":
            med = [k for k in range(i) if toks[k].t == "word" and toks[k].text in L.MEDIUM_WORDS]
            if med and max(med) > max(prv, default=-1):
                if sc.medium and L.MEDIUM_WORDS[toks[max(med)].text] != sc.medium[0]:
                    t.used = False
                else:
                    sc.medium_density = (t.v, t.text)
            else:
                give(owner, "density", t.v, t.text)
        elif t.dim == "accel":
            if near & {"accelerates", "accelerating", "accelerated", "acceleration"} \
                    and not near & {"gravity", "gravitational", "g", "free-fall"}:
                t.used = False
            else:
                sc.accel = (t.v, " ".join(_words(toks, i, 1) + [t.text]))
    said = {L.PLURALS.get(x.text, x.text) for x in toks}
    if said & ELASTIC:
        if not said & {"wall"} or said & L.GROUND_NOUNS:
            sc.flags["elastic_ground"] = True
        if said & {"wall"} or not said & L.GROUND_NOUNS:
            sc.flags["elastic_wall"] = True
    surfaces = L.ANCHOR_NOUNS | L.GROUND_NOUNS | L.INCLINE_NOUNS
    said_role = {L.PLURALS.get(x.text, x.text) for k, x in enumerate(toks)
                 if not (x.text in VERB_COLLIDE and _ahead_noun(toks, k, surfaces) is not None)}
    onto = said & VERB_DROP and any(
        x.text == "onto" and (j := _ahead_noun(toks, k, set(L.BODY_NOUNS))) is not None and j in noun_at
        for k, x in enumerate(toks))
    if onto:
        sc.flags.setdefault("collide", "onto")
    for key, words in (("role", VERB_COLLIDE | PAIR_WORDS | ({"onto"} if onto else set())), ("pair", PAIR_WORDS), ("ramp", L.INCLINE_NOUNS), ("wall", {"wall"}), ("elastic", ELASTIC),
                       ("inelastic", INELASTIC), ("pendulum", {"pendulum"} | L.ROD_NOUNS)):
        if (said_role if key == "role" else said) & words:
            named = list({id(x): x for x in noun_at.values()}.values())
            if key in ("ramp", "wall", "pendulum"):
                at = min(k for k, x in enumerate(toks) if L.PLURALS.get(x.text, x.text) in words)
                before = [k for k in noun_at if k < at]
                named = [noun_at[max(before)]] if before else named
            hits = [k for k, x in enumerate(toks) if x.text in VERB_COLLIDE and _ahead_noun(toks, k, surfaces) is None]
            if key == "role" and hits:
                before = [k for k in noun_at if k < hits[0]]
                named = [noun_at[max(before)]] if before and noun_at[max(before)].count > 1 else named
            mark = "away" if key == "wall" and "away from" in " ".join(_words(toks, at, 4)) else True
            for th in named:
                th.attrs.setdefault(key, (mark, None))
    _mark(toks, {"radius", "diameter", "side", "edge", "wide", "from", "height", "high", "above", "deep", "depth",
                 "apart", "separated", "distance", "between", "long", "length", "stretched", "compressed",
                 "displaced", "pulled", "extended"})


MAX_STEPS = 500_000  # an assumed t_end never asks for more steps than this


# --- build ---------------------------------------------------------------------------------------------------------


def _r(x, nd=12):
    return float(f"{x:.{nd}g}") if isinstance(x, float) else x


def _vec(*xs):
    return [_r(float(x)) + 0.0 for x in xs]


def extent(shape: Node, n) -> float:
    t = shape.attrs["type"]
    if t == "sphere":
        return shape.attrs["radius"]
    if t == "box":
        return sum(abs(n[k]) * shape.attrs["size"][k] / 2 for k in range(3))
    return 0.0


def build(sc: Scene, text: str) -> Node:
    flags = sc.flags
    u = Node("universe", "universe")
    u.fix("units", "SI").fix("axes", "z-up").fix("engine", ENGINE)
    u.set("dt", 0.001)

    # gravity
    g = Node("field", "gravity").fix("type", "gravity")
    if sc.accel:
        gmag, gread = sc.accel
    elif sc.gravity:
        gmag, gread = sc.gravity
    else:
        gmag, gread = L.G0, None
    gmag = abs(gmag)
    g.set("g", _vec(0, 0, -gmag), gread)
    u.children.append(g)

    fluid = None
    if sc.medium:
        name, words = sc.medium
        rho, mu = L.MEDIA[name]
        fluid = Node("field", "fluid").fix("type", "fluid").set("medium", name, words)
        fluid.set("density", *(sc.medium_density or (rho, None))).set("viscosity", mu)
        if sc.surface:
            fluid.set("surface", 0.0, words)
        u.children.append(fluid)

    # static bodies
    ground = None
    incline_n = None
    wants_ground = sc.ground is not None or (gmag > 0 and sc.incline is None and sc.pendulum is None
                                             and not (sc.springs and flags.get("hang")) and not (fluid and "surface" not in fluid.attrs))
    if sc.incline is not None:
        th = sc.incline.get("angle", (30.0, None))
        rad = math.radians(th[0])
        incline_n = _vec(math.sin(rad), 0, math.cos(rad))
        inc = Node("body", "incline").set("name", "incline", sc.incline["words"]).set("static", True, sc.incline["words"])
        inc.fix("position", _vec(0, 0, 0)).fix("velocity", _vec(0, 0, 0))
        sh = Node("shape", "incline.shape").set("type", "plane", sc.incline["words"]).set("normal", incline_n, th[1]).set("offset", 0.0)
        inc.children += [sh, _material("incline", sc.incline.get("material"), sc.incline_frictionless or flags.get("frictionless"), L.DEFAULT_GROUND)]
        u.children.append(inc)
    if wants_ground:
        words = sc.ground["words"] if sc.ground else None
        ground = Node("body", "ground").set("name", "ground", words).set("static", True, words)
        depth = 0.0
        dread = None
        if fluid is not None and "surface" in fluid.attrs:
            depth, dread = sc.depth if sc.depth else (5.0, None)
        ground.fix("position", _vec(0, 0, 0)).fix("velocity", _vec(0, 0, 0))
        sh = Node("shape", "ground.shape").set("type", "plane", words).set("normal", _vec(0, 0, 1)).set("offset", _r(-depth) + 0.0, dread)
        gm = sc.ground.get("material") if sc.ground else None
        fr = sc.ground_frictionless or flags.get("frictionless")
        if fr is None and sc.ground is None and (sc.springs or flags.get("collide")):
            ground_mat = _material("ground", gm, None, L.DEFAULT_GROUND)
            ground_mat.set("friction", 0.0)
        else:
            ground_mat = _material("ground", gm, fr, L.DEFAULT_GROUND)
        if sc.ground_restitution:
            ground_mat.set("restitution", *sc.ground_restitution)
        ground.children += [sh, ground_mat]
        u.children.append(ground)

    # dynamic bodies
    things = sc.things or []
    if not things and (sc.pendulum or sc.springs or sc.incline or fluid):
        things = [Thing("bob" if (sc.pendulum or sc.springs) else "ball", "sphere" if not sc.incline else "box")]
        things[0].attrs["_default"] = True
    for th in things:
        for key, value, words in sc.orphans:
            th.attrs.setdefault(key, (value, words))
    sc.orphans.clear()
    dyn = []
    for th in things:
        for k in range(th.count):
            name = th.noun if th.count == 1 and sum(1 for x in things if x.noun == th.noun) == 1 else f"{th.noun}{len([d for d in dyn if d.attrs['name'].startswith(th.noun)]) + 1}"
            dyn.append(_body(th, name, flags))
            if k < len(th.attrs.get("speeds", [])):
                dyn[-1].attrs["_speed"] = th.attrs["speeds"][k]
    up = _vec(0, 0, 1)

    def rest_z(b, n=up):
        return extent(b.child("shape"), n)

    def place(b, pos, vel, pread=None, vread=None):
        b.set("position", _vec(*pos), pread).set("velocity", _vec(*vel), vread)

    def speed_of(b):
        return b.attrs.pop("_speed", (None, None))

    def angle_of(b):
        return b.attrs.pop("_angle", (None, None))

    def height_of(b):
        return b.attrs.pop("_height", (None, None))

    def both(*reads):
        return " ".join(r for r in reads if r) or None

    def launch(v, ang, d, default):
        if ang is not None:
            a = math.radians(ang)
            return (v * math.cos(a), 0, v * math.sin(a))
        d = d or default
        if d == "up":
            return (0, 0, v)
        return (0, 0, -v) if d == "down" else (v, 0, 0)

    t_hint = None
    scales = []  # fastest time scales the step must resolve
    joints = []
    if sc.pendulum is not None and dyn:
        b = next((x for x in dyn if x.id.startswith("bob")), None) or next(
            (x for x in dyn if "_pendulum" in x.attrs), None) or next(
            (x for x in dyn if "_angle" not in x.attrs and "_height" not in x.attrs), dyn[0])
        length, lread = sc.pendulum.get("length", (1.0, None))
        ang, aread = sc.pendulum.get("angle", (10.0, None))
        top = length + 0.5 + (0.0 if ground is None else rest_z(b))
        anchor = _anchor(sc.anchor or "pivot", (0, 0, top), sc.anchor)
        u.children.append(anchor)
        a = math.radians(ang)
        v, vread = speed_of(b)
        place(b, (length * math.sin(a), 0, top - length * math.cos(a)),
              ((v or 0.0) * math.cos(a), 0, (v or 0.0) * math.sin(a)), aread, vread)
        angle_of(b), height_of(b)
        rod = Node("joint", "rod").set("type", "rod", sc.pendulum["words"]).fix("a", anchor.id).fix("b", b.id).set("length", _r(length), lread)
        joints.append(rod)
        if gmag > 0:
            t_hint = 4 * 2 * math.pi * math.sqrt(length / gmag)
        rest = [x for x in dyn if x is not b]
    elif sc.springs and dyn:
        sp = sc.springs[0]
        k, kread = sp.get("stiffness", (100.0, None))
        rl, rlread = sp.get("length", (0.5, None))
        disp, dread = sp.get("stretch", (None, None))
        if disp is None and "compress" in sp:
            disp, dread = -sp["compress"][0], sp["compress"][1]
        for key in ("stretch_to", "compress_to"):
            if disp is None and key in sp:
                disp, dread = sp[key][0] - rl, sp[key][1]
        if disp is None and "at_rest_length" in flags:
            disp, dread = 0.0, flags["at_rest_length"]
        damping, cread = sp.get("damping", (0.0, None))
        vertical = bool(flags.get("hang")) or sc.anchor == "ceiling"
        words = set(re.findall(r"[a-z]+", text.lower()))
        pair = len(dyn) >= 2 and not vertical and sc.anchor is None and bool(words & PAIR_WORDS)
        cast = sorted(dyn, key=lambda b: ("_pair" not in b.attrs, "_role" not in b.attrs))
        held = cast[:2] if pair else ([b for b in dyn if "_spring" in b.attrs] or [b for b in dyn if "_height" not in b.attrs] or dyn)[:1]
        kick = {b.id: speed_of(b) for b in held}
        if disp is None and any(v for v, _ in kick.values()):
            disp, dread = 0.0, None
        if disp is None:
            disp, dread = 0.1, None
        if pair:
            a_b, b_b = cast[0], cast[1]
            za, zb = (rest_z(a_b), rest_z(b_b)) if ground else (0.0, 0.0)
            place(a_b, (0, 0, za), (kick[a_b.id][0] or 0.0, 0, 0), None, kick[a_b.id][1])
            span, dz = rl + disp, zb - za
            xb = math.sqrt(span * span - dz * dz) if span > abs(dz) else span
            place(b_b, (xb, 0, zb), (kick[b_b.id][0] or 0.0, 0, 0), dread, kick[b_b.id][1])
            ends = (a_b.id, b_b.id)
            rest = cast[2:]
            mu_ = a_b.attrs["mass"] * b_b.attrs["mass"] / (a_b.attrs["mass"] + b_b.attrs["mass"])
        else:
            b = held[0]
            if vertical:
                top = rl + abs(disp) + 2.0
                anchor = _anchor(sc.anchor or "ceiling", (0, 0, top), sc.anchor)
                d = b.attrs.pop("_dir", (None, None))[0]
                place(b, (0, 0, top - rl - disp), launch(kick[b.id][0] or 0.0, None, d, "down"), dread, kick[b.id][1])
            else:
                z = rest_z(b) if ground else 0.0
                anchor = _anchor(sc.anchor or "wall", (-rl, 0, z), sc.anchor)
                d = b.attrs.pop("_dir", (None, None))[0]
                place(b, (disp, 0, z), launch(kick[b.id][0] or 0.0, None, d, "side"), dread, kick[b.id][1])
            u.children.append(anchor)
            ends = (anchor.id, b.id)
            rest = [x for x in dyn if x is not b]
            mu_ = b.attrs["mass"]
        for b in held:
            speed_of(b), angle_of(b), height_of(b)
        spring = Node("joint", "spring").set("type", "spring", sp["words"]).fix("a", ends[0]).fix("b", ends[1])
        spring.set("stiffness", _r(k), kread).set("rest_length", _r(rl), rlread).set("damping", _r(damping), cread)
        joints.append(spring)
        t_hint = 4 * 2 * math.pi * math.sqrt(mu_ / k)
        scales.append(2 * math.pi * math.sqrt(mu_ / k) / 20)
        if damping > 0:
            scales.append(mu_ / damping / 2)
    elif flags.get("collide") and len(dyn) >= 2:
        cast = sorted(dyn, key=lambda b: ("_role" not in b.attrs, b.attrs.get("_speed", (None,))[0] == 0.0))
        a_b, b_b = cast[0], cast[1]
        sep, sread = sc.sep if sc.sep else (2.0, None)
        va, varead = speed_of(a_b)
        vb, vbread = speed_of(b_b)
        if flags.get("drop") and not va and not vb and ("_height" in a_b.attrs) != ("_height" in b_b.attrs):
            if "_height" in b_b.attrs:
                a_b, b_b = b_b, a_b
            h, hread = height_of(a_b)
            place(b_b, (0, 0, rest_z(b_b) if ground else 0.0), (0, 0, 0))
            place(a_b, (0, 0, h), (0, 0, 0), hread)
            t_hint = 3 * math.sqrt(2 * max(h, 0.0) / gmag) + 1.0 if gmag > 0 else None
        else:
            if va is None:
                va, varead = (1.0, None)
            vb = vb or 0.0
            ang, aread = angle_of(a_b)
            ang_b, bread = angle_of(b_b)
            ha, hb = height_of(a_b), height_of(b_b)
            ha, hb = (ha if ha[0] is not None else hb), (hb if hb[0] is not None else ha)
            za, zb = ((h[0] if h[0] is not None else (rest_z(b) if ground else 0.0))
                      for h, b in ((ha, a_b), (hb, b_b)))
            place(a_b, (-(sep / 2 + rest_z(a_b, (1, 0, 0))), 0, za), launch(va, ang, a_b.attrs.pop("_dir", (None,))[0], "side"),
                  both(sread, ha[1]), both(varead, aread if ang is not None else None))
            vel_b = launch(vb, ang_b, b_b.attrs.pop("_dir", (None,))[0], "side") if vb else (0.0, 0.0, 0.0)
            place(b_b, (sep / 2 + rest_z(b_b, (1, 0, 0)), 0, zb), (-vel_b[0], 0, vel_b[2]), both(sread, hb[1]),
                  both(vbread, bread if ang_b is not None and vb else None))
            closing = a_b.attrs["velocity"][0] + vel_b[0]
            t_hint = 2 * sep / closing + 1.0 if closing > 1e-9 else None
        for b in (a_b, b_b):
            angle_of(b)
        rest = cast[2:]
    elif sc.incline is not None and dyn:
        cast = sorted(dyn, key=lambda b: "_ramp" not in b.attrs)
        b = cast[0]
        v, vread = speed_of(b)
        ang, aread = angle_of(b)
        h, hread = height_of(b)
        d, dread = b.attrs.pop("_dir", (None, None))
        plumb = d == "down" and (dread or "").split()[0] in ("straight", "vertically")
        n = incline_n
        z = extent(b.child("shape"), n)
        rad = math.atan2(n[0], n[2])
        down = (math.cos(rad), 0, -math.sin(rad))
        if h is not None:
            place(b, (0, 0, h), launch(v or 0.0, ang, d, "down"), hread, both(vread, aread if ang is not None else None))
            if gmag > 0:
                vz = b.attrs["velocity"][2]
                t_hint = (vz + math.sqrt(vz * vz + 2 * gmag * max(h, 0.0))) / gmag + 5.0
        else:
            sign = -1.0 if d == "upslope" else 1.0
            vel = (launch(v or 0.0, ang, d, "down") if ang is not None or plumb or d not in (None, "down", "upslope")
                   else tuple(sign * (v or 0.0) * c for c in down))
            s = 1.0 / math.sin(rad) if ground is not None and rad > 0 else 0.0
            place(b, (n[0] * z - s * down[0], 0, n[2] * z - s * down[2]), vel, None, both(vread, aread if ang is not None else None))
        rest = cast[1:]
    else:
        rest = dyn
    fall_hint = t_hint is None
    for i, b in enumerate(rest):
        v, vread = speed_of(b)
        ang, aread = angle_of(b)
        h, hread = height_of(b)
        d = b.attrs.pop("_dir", (None, None))[0]
        x = 1.5 * (i + (sc.incline is not None))
        if fluid is not None and "surface" in fluid.attrs and h is None:
            z = 0.0 if "_submerged" not in b.attrs else -min(1.0, sc.depth[0] / 2) if sc.depth else -1.0
        elif h is not None:
            z = h
        elif ground is not None:
            z = rest_z(b)
        else:
            z = 0.0
        vel = launch(v, ang, d, "side") if v else (0.0, 0.0, 0.0)
        place(b, (x, 0 if rest is dyn else 1.5, z), vel, hread, both(vread, aread if v else None) if v is not None else None)
        if gmag > 0 and (fall_hint or h is not None):
            vz = vel[2]
            fall = (vz + math.sqrt(vz * vz + 2 * gmag * max(z, 0.0))) / gmag
            t_hint = max(t_hint or 0.0, 10.0 if fluid is not None else 3 * fall + 1.0)
    if sc.anchor == "wall" and sc.two_walls and sc.pendulum is None and not sc.springs and dyn:
        sep, sread = sc.wall_sep or sc.sep or (2.0, None)
        half = sep / 2
        named = [b for b in dyn if "_wall" in b.attrs] or dyn
        if not any(b.attrs["velocity"][0] for b in named) and (flags.get("move") or flags.get("collide")):
            for b in named[:1]:
                if not any(b.attrs["velocity"]) and "velocity" not in b.read:
                    b.set("velocity", _vec(1.0, 0, 0))
        for k, b in enumerate(dyn):
            rx = rest_z(b, (1, 0, 0))
            if abs(b.attrs["position"][0]) + rx >= half:
                b.attrs["position"][0] = 0.0
                if k > 0:
                    b.attrs["position"][1] = 1.5 * k
        for wid, nx, x_w in (("wall1", 1, -half), ("wall2", -1, half)):
            wall = Node("body", wid).set("name", wid, "walls").set("static", True, "walls")
            wall.fix("position", _vec(x_w, 0, 0)).fix("velocity", _vec(0, 0, 0))
            sh = Node("shape", f"{wid}.shape").set("type", "plane", "walls").set("normal", _vec(nx, 0, 0)).set("offset", _r(nx * x_w) + 0.0, sread)
            wm = _material(wid, sc.anchor_material, sc.anchor_frictionless, L.DEFAULT_GROUND)
            if sc.anchor_restitution:
                wm.set("restitution", *sc.anchor_restitution)
            wall.children += [sh, wm]
            u.children.append(wall)
        vx = max(abs(b.attrs["velocity"][0]) for b in named)
        if vx > 0:
            t_hint = max(t_hint or 0.0, 4 * sep / vx + 1.0)
    elif sc.anchor == "wall" and sc.pendulum is None and not sc.springs and dyn:
        dist, sread = sc.wall_sep or sc.sep or (2.0, None)
        away = [b for b in dyn if b.attrs.get("_wall", (None,))[0] == "away"]
        named = [b for b in dyn if "_wall" in b.attrs and b not in away] or away or dyn
        movers = [b for b in named if b.attrs["velocity"][0] > 0]
        if not movers and (flags.get("move") or flags.get("collide")):
            movers = [b for b in named if not any(b.attrs["velocity"]) and "velocity" not in b.read][:1]
            for b in movers:
                b.set("velocity", _vec(1.0, 0, 0))
        movers = movers or dyn[:1]
        behind = named is away if away else re.search(r"\baway from (?:the |a |an )?(?:\w+ )?wall\b", text.lower()) is not None
        if behind:
            x_w = min(b.attrs["position"][0] - rest_z(b, (-1, 0, 0)) for b in movers) - dist
        else:
            x_w = max(b.attrs["position"][0] + rest_z(b, (1, 0, 0)) for b in movers) + dist
        nx = 1 if behind else -1
        edge = (max if behind else min)(b.attrs["position"][0] for b in movers)
        beyond = [b for b in dyn if b not in movers and ((b.attrs["position"][0] - x_w) * nx < 0 or b in away)]
        for k, b in enumerate(beyond):
            b.attrs["position"][0] = edge + nx * 1.5 * (k + 1)
            if b in away:
                b.attrs["velocity"][0] = nx * abs(b.attrs["velocity"][0])
        wall = Node("body", "wall").set("name", "wall", "wall").set("static", True, "wall")
        wall.fix("position", _vec(x_w, 0, 0)).fix("velocity", _vec(0, 0, 0))
        sh = Node("shape", "wall.shape").set("type", "plane", "wall").set("normal", _vec(nx, 0, 0)).set("offset", _r(nx * x_w) + 0.0, sread)
        wm = _material("wall", sc.anchor_material, sc.anchor_frictionless, L.DEFAULT_GROUND)
        if sc.anchor_restitution:
            wm.set("restitution", *sc.anchor_restitution)
        wall.children += [sh, wm]
        u.children.append(wall)
        vx = max(abs(b.attrs["velocity"][0]) for b in movers)
        if vx > 0:
            t_hint = max(t_hint or 0.0, 2 * dist / vx + 1.0)
    sizes = [rest_z(b, (1, 0, 0)) for b in dyn if b.child("shape").attrs["type"] != "point"]
    floor = ground.child("shape").attrs["offset"] if ground is not None else None

    def impact_speed(b):
        v2 = sum(c * c for c in b.attrs["velocity"])
        if floor is not None:
            v2 += 2 * gmag * max(b.attrs["position"][2] - floor - rest_z(b), 0.0)
        return math.sqrt(v2)

    speeds = sorted(impact_speed(b) for b in dyn)
    if len(sizes) >= 2 and sum(speeds[-2:]) > 0:
        scales.append(min(sizes) / sum(speeds[-2:]))
    if fluid is not None:
        for b in dyn:
            sh = b.child("shape")
            if sh.attrs["type"] == "sphere":
                r = sh.attrs["radius"]
                area, cd = math.pi * r * r, 0.47
            elif sh.attrs["type"] == "box":
                r = (3 * math.prod(sh.attrs["size"]) / (4 * math.pi)) ** (1 / 3)
                area, cd = sh.attrs["size"][0] * sh.attrs["size"][1], 1.05
            else:
                continue
            drop = max(b.attrs["position"][2] - fluid.attrs.get("surface", math.inf), 0.0)
            speed = math.sqrt(sum(c * c for c in b.attrs["velocity"]) + 2 * gmag * drop)
            drag = 6 * math.pi * fluid.attrs["viscosity"] * r + 0.5 * fluid.attrs["density"] * cd * area * speed
            if drag > 0:
                scales.append(b.attrs["mass"] / drag / 2)
    if sc.dt:
        u.set("dt", _r(sc.dt[0]), sc.dt[1])
    elif scales and min(scales) < u.attrs["dt"]:
        e = 10.0 ** math.floor(math.log10(min(scales)))
        u.set("dt", _r(math.floor(min(scales) / e) * e))
    u.children += dyn + joints
    elastic = {b.id for b in dyn if "_elastic" in b.attrs}
    inelastic = {b.id for b in dyn if "_inelastic" in b.attrs} - elastic
    for n in u.walk():
        n.attrs.pop("_default", None)
        n.attrs.pop("_dir", None)
        n.attrs.pop("_spring", None)
        n.attrs.pop("_role", None)
        n.attrs.pop("_pair", None)
        n.attrs.pop("_ramp", None)
        n.attrs.pop("_wall", None)
        n.attrs.pop("_elastic", None)
        n.attrs.pop("_inelastic", None)
        n.attrs.pop("_submerged", None)
        n.attrs.pop("_pendulum", None)
        is_wall_mat = n.id in ("wall.material", "wall1.material", "wall2.material")
        if n.kind == "material" and flags.get("elastic") and not (is_wall_mat and sc.anchor_restitution) \
                and not (n.id == "ground.material" and (sc.ground_restitution or "elastic_ground" not in flags)) \
                and not (is_wall_mat and "elastic_wall" not in flags) \
                and not (elastic and n.id.removesuffix(".material") in {b.id for b in dyn} - elastic):
            n.set("restitution", 1.0, flags["elastic"])
        owner = n.id.removesuffix(".material")
        if n.kind == "material" and flags.get("inelastic") and owner in {b.id for b in dyn} \
                and (owner in inelastic or not inelastic and not flags.get("elastic")):
            n.set("restitution", 0.0, flags["inelastic"])
    if sc.t_end:
        u.set("t_end", _r(sc.t_end[0]), sc.t_end[1])
    else:
        t = t_hint if t_hint is not None else 5.0
        u.set("t_end", min(max(round(t, 1), 2.0), 60.0, _r(MAX_STEPS * u.attrs["dt"])))
    u.read["text"] = text.strip()
    return u


def _material(owner_id, mat, frictionless, default):
    name, words = mat if mat else (default, None)
    rho, e, mu = L.MATERIALS[name]
    m = Node("material", f"{owner_id}.material").set("name", name, words).set("density", rho).set("restitution", e)
    if frictionless:
        m.set("friction", 0.0, frictionless)
    else:
        m.set("friction", mu)
    return m


def _anchor(noun, pos, read):
    a = Node("body", noun).set("name", noun, read).set("static", True, read)
    a.set("position", _vec(*pos)).fix("velocity", _vec(0, 0, 0))
    a.children.append(Node("shape", f"{noun}.shape").set("type", "point", read))
    return a


def _body(th: Thing, name: str, flags) -> Node:
    at = th.attrs
    b = Node("body", name)
    b.set("name", name, th.noun if "_default" not in at else None)
    mat = at.get("material")
    m = _material(name, mat, None, L.DEFAULT_MATERIAL)
    if "density" in at:
        m.set("density", _r(at["density"][0]), at["density"][1])
    rho = m.attrs["density"]
    sh = Node("shape", f"{name}.shape").set("type", th.shape, th.noun if "_default" not in at else None)
    mass = at.get("mass")
    if th.shape == "sphere":
        if "radius" in at:
            r, rread = at["radius"]
        elif mass:
            r, rread = (3 * mass[0] / (4 * math.pi * rho)) ** (1 / 3), None
        else:
            r, rread = 0.1, None
        sh.set("radius", _r(r), rread)
        vol = 4 / 3 * math.pi * r ** 3
    elif th.shape == "box":
        if "edge" in at:
            e, eread = at["edge"]
        elif mass:
            e, eread = (mass[0] / rho) ** (1 / 3), None
        else:
            e, eread = 0.2, None
        sh.set("size", _vec(e, e, e), eread)
        vol = e ** 3
    else:
        vol = 0.0
    if mass:
        b.set("mass", _r(mass[0]), mass[1])
    elif vol:
        b.set("mass", _r(rho * vol))
    else:
        b.set("mass", 1.0)
    b.fix("static", False)
    for key in ("speed", "angle", "height", "dir", "spring", "role", "pair", "ramp", "wall", "elastic", "inelastic", "submerged", "pendulum"):
        if key in at:
            b.attrs["_" + key] = at[key]
    b.children += [sh, m]
    return b
