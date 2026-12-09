"""READ a steering sentence: what to observe, what to aim for, and which knob of the universe to turn.

Like `read`, it is rule-based and deterministic, and words it cannot use are returned, never dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .read import tokenize

# observable -> (unit dimension of a target, words that name it)
OBSERVE = {
    "range": ("length", {"land", "lands", "landing", "range", "away", "far", "farther", "farthest", "further", "furthest",
                         "distance", "travel", "travels", "carry", "carries", "downrange", "slide", "slides", "sliding"}),
    "z_max": ("length", {"high", "higher", "highest", "height", "rise", "rises", "apex", "peak", "altitude", "top"}),
    "speed": ("speed", {"impact", "speed", "fast", "faster", "fastest", "slowest", "hit", "hits", "strike", "strikes"}),
    "t": ("time", {"flight", "airborne", "time", "quickest", "soonest", "after"}),
    "period": ("time", {"period", "oscillate", "oscillates", "oscillation", "swing", "swings", "tick", "ticks"}),
}
MAX = {"farthest", "furthest", "farther", "further", "highest", "higher", "fastest", "faster", "longest", "maximum",
       "maximise", "maximize", "maximal", "max", "most", "greatest", "largest"}
MIN = {"shortest", "quickest", "soonest", "minimum", "minimise", "minimize", "minimal", "min", "least", "lowest",
       "slowest", "smallest"}
EXTREME_OBS = {"farthest": "range", "furthest": "range", "farther": "range", "further": "range", "highest": "z_max",
               "higher": "z_max", "lowest": "z_max", "fastest": "speed", "faster": "speed", "slowest": "speed",
               "quickest": "t", "soonest": "t"}

# control -> (unit dimension, words that name it)
CONTROLS = {
    "angle": ("angle", {"angle", "aim", "aimed", "elevation", "tilt", "inclination"}),
    "speed": ("speed", {"speed", "fast", "velocity", "hard", "quickly"}),
    "height": ("length", {"height", "high", "tall", "elevated"}),
    "length": ("length", {"length"}),
    "stiffness": ("stiffness", {"stiffness", "stiff", "stiffer", "constant", "k"}),
    "mass": ("mass", {"mass", "heavy", "heavier", "weight", "weigh", "massive"}),
}
# a control word right after one of these names the control even if it also names the observable ("changing the speed")
ARTICLES = {"the", "its", "a", "an", "their"}
CUE = {"changing", "change", "varying", "vary", "adjusting", "adjust", "tuning", "tune", "choose", "pick", "set", "launch",
       "drop", "initial", "starting", "release"}
HOLD_BEFORE = {"keep", "keeping", "hold", "holding", "fix", "fixing"}
HOLD_AFTER = {"fixed", "constant", "unchanged", "held"}
KNOWN = set().union(*(w for _, w in OBSERVE.values()), *(w for _, w in CONTROLS.values()), MAX, MIN,
                    HOLD_BEFORE, HOLD_AFTER) | set(
    """a an the of is are was were be it its to and at by in on from for so that what which how must should would
    can could does do did need needs make makes made we i you choose chosen pick find set adjust adjusted change changed
    vary varied tune tuned between thrown throw launched launch dropped drop released release kicked fired shot
    ground floor exactly just possible ball block bob it's has have given keep with when as reach reaches changing
    changes spring rod string pendulum by into lands stop stops stopping""".split()) | CUE


@dataclass
class Goal:
    observable: str  # range | z_max | speed | t | period (per body, see water.flow.OBSERVABLES)
    mode: str  # target | max | min
    target: float | None = None
    control: str | None = None  # angle | speed | height | length | stiffness | mass; None = let the flow choose
    bounds: tuple | None = None  # (lo, hi) in SI units (degrees for angle)
    body: str | None = None
    words: dict = field(default_factory=dict)  # observable/target/control/bounds -> source words
    unread: list = field(default_factory=list)
    held: list = field(default_factory=list)  # controls the goal keeps fixed


def _held(words, k):
    """A control word the goal keeps fixed ("keep the speed fixed"), or the word saying so."""
    ctl = lambda w: any(w in ws for _, ws in CONTROLS.values())
    if words[k] in HOLD_AFTER and any(ctl(w) for w in words[max(0, k - 2):k]):
        return True
    return bool(set(words[k + 1:k + 3]) & HOLD_AFTER or set(words[max(0, k - 3):k]) & HOLD_BEFORE)


def _cued(words, k):
    return k > 0 and (words[k - 1] in CUE or (k > 1 and words[k - 1] in ARTICLES and words[k - 2] in CUE))


def steer(text: str, names=()) -> Goal:
    """READ what the universe should do, e.g. "land 30 m away", "farthest", "a period of 2 s"."""
    toks = [t for s in tokenize(text) for t in s]
    words = [t.text for t in toks if t.t == "word"]
    obs = mode = target = None
    src = {}

    bounds = None
    held = set()
    for i, t in enumerate(toks):
        if t.t == "word" and t.text == "between" and i + 3 < len(toks) and toks[i + 2].text == "and" \
                and toks[i + 1].t in ("num", "qty") and toks[i + 3].t in ("num", "qty"):
            lo, hi = toks[i + 1], toks[i + 3]
            if lo.dim and hi.dim and lo.dim != hi.dim:
                held |= {id(lo), id(hi)}
                continue
            dim = hi.dim or lo.dim
            lv, hv = lo.v, hi.v
            if bool(lo.dim) != bool(hi.dim):
                ref = hi if hi.dim else lo
                unit = next(x for st in tokenize(re.sub(r"^-?[\d.e+-]+", "1", ref.text)) for x in st if x.t == "qty")
                lv, hv = (lv * unit.v, hv) if hi.dim else (lv, hv * unit.v)
            bounds = (min(lv, hv), max(lv, hv), dim)
            src["bounds"] = " ".join(x.text for x in toks[i:i + 4])
            btoks = toks[i:i + 4]
            for x in btoks:
                x.used = True

    for i, t in enumerate(toks):
        before = [x.text for x in toks[max(0, i - 4):i] if x.t == "word"]
        after = [x.text for x in toks[i + 1:i + 3] if x.t == "word"]
        tied = i > 0 and toks[i - 1].t == "word" and toks[i - 1].text in ("at", "to")
        if t.t == "qty" and not t.used and (tied and set(before) & (HOLD_BEFORE | HOLD_AFTER) or set(after) & HOLD_AFTER):
            t.used = True
    qtys = [i for i, t in enumerate(toks) if t.t == "qty" and not t.used and id(t) not in held and t.dim in ("length", "speed", "time")]
    if qtys:
        i = qtys[0]
        q = toks[i]
        if q.dim == "length":
            widx = [j for j, x in enumerate(toks) if x.t == "word"]
            near = sorted((abs(j - i), j, o) for k, j in enumerate(widx) if abs(j - i) <= 4 and not _cued(words, k)
                          for o in ("z_max", "range") if toks[j].text in OBSERVE[o][1])
            obs = near[0][2] if near else "range"
        elif q.dim == "speed":
            obs = "speed"
        else:
            obs = "period" if set(words) & OBSERVE["period"][1] else "t"
        mode, target = "target", q.v
        q.used = True
        src["target"] = q.text
    else:
        ext = next((w for w in words if w in MAX or w in MIN), None)
        if ext:
            mode = "max" if ext in MAX else "min"
            src["mode"] = ext
            obs = EXTREME_OBS.get(ext)
        k0 = words.index(ext) if ext else 0
        near = sorted((abs(k - k0), k, o) for k, w in enumerate(words) if not _cued(words, k)
                      for o, (_, ws) in OBSERVE.items() if w in ws)
        if ext and not any(ext in ws for _, ws in OBSERVE.values()):
            j, head = k0 + 1, None
            while j < len(words) and not _cued(words, j):
                o = next((o for o, (_, ws) in OBSERVE.items() if words[j] in ws), None)
                if o is None:
                    break
                head, j = o, j + 1
            obs = head or obs
        if obs is None:
            obs = near[0][2] if near else None
            if obs and ext in ("longest", "shortest") and obs not in ("t", "period", "range"):
                obs = None
        if mode is None:
            raise ValueError(f"no goal in {text!r}: give a target quantity (\"land 30 m away\") or an extreme (\"farthest\")")
        obs = obs or "range"
    src["observable"] = obs

    control, held = None, []
    skip = {"speed": "speed", "z_max": "height"}.get(obs)
    for k, w in enumerate(words):
        cued = _cued(words, k)
        if _held(words, k):
            held += [c for c, (_, ws) in CONTROLS.items() if w in ws and words[k] not in HOLD_AFTER]
            continue
        c = next((c for c, (_, ws) in CONTROLS.items() if w in ws and (c != skip or cued)), None)
        if c:
            control = c
            src["control"] = w
            nth = words[:k].count(w)
            break
    if bounds is not None:
        lo, hi, dim = bounds
        if control is None:
            order = ["length", "stiffness", "mass"] if obs == "period" else list(CONTROLS)
            control = next((c for c in order if CONTROLS[c][0] == dim), None)
        if control is None or (dim and CONTROLS[control][0] != dim):
            src.pop("bounds")
            bounds = None
            for x in btoks:
                x.used = False
        else:
            bounds = (lo, hi)

    low = text.lower()
    hits = sorted((m.start(), -len(n), n) for n in names
                  for m in re.finditer(rf"(?<![a-z0-9]){re.escape(n.lower())}(?![a-z0-9])", low))
    cws = list(re.finditer(rf"(?<![a-z0-9]){re.escape(src['control'])}(?![a-z0-9])", low)) if "control" in src else []
    cw = cws[min(nth, len(cws) - 1)] if cws else None
    if cw and hits:
        hits.sort(key=lambda h: (abs(h[0] - cw.start()), h[0], h[1]))
    body = hits[0][2] if hits else None
    used = {x.text for x in toks if x.used}
    unread = [x.text for x in toks if not x.used and (x.t != "word" or (x.text not in KNOWN and x.text not in names))]
    unread = [u for u in unread if u not in used]
    return Goal(obs, mode, target, control, bounds, body, src, unread, held)
