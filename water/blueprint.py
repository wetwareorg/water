"""The BLUEPRINT: one `<universe>` element holding the tree, the run and what was observed."""

from __future__ import annotations

from xml.sax.saxutils import escape, quoteattr

from .mechanics import simulate
from .read import read
from .tree import ENGINE, Node, tree_id, validate


def num(x) -> str:
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, (int, float)):
        s = f"{x:.6g}"
        return "0" if s == "-0" else s
    if isinstance(x, list):
        return " ".join(num(v) for v in x)
    return str(x)


def _attrs(pairs) -> str:
    return "".join(f" {k}={quoteattr(num(v))}" for k, v in pairs if v is not None)


def _node(n: Node, depth: int) -> list[str]:
    pad = "  " * depth
    pairs = [("id", n.id)] + list(n.attrs.items())
    pairs += [(f"read.{k}", v) for k, v in sorted(n.read.items()) if k != "text"]
    if n.assumed:
        pairs.append(("assumed", " ".join(sorted(n.assumed))))
    head = f"{pad}<{n.kind}{_attrs(pairs)}"
    if not n.children:
        return [head + "/>"]
    lines = [head + ">"]
    for c in n.children:
        lines += _node(c, depth + 1)
    return lines + [f"{pad}</{n.kind}>"]


def render(tree: Node, obs: dict, unread: list[str]) -> str:
    lines = [f"<universe{_attrs([('id', tree_id(tree)), ('engine', ENGINE), ('units', tree.attrs['units']), ('axes', tree.attrs['axes'])])}>"]
    lines.append(f"  <read>{escape(tree.read.get('text', ''))}</read>")
    lines.append("  <tree>")
    for c in tree.children:
        lines += _node(c, 2)
    lines.append("  </tree>")
    lines.append(f"  <mechanics{_attrs([('integrator', 'velocity-verlet'), ('dt', tree.attrs['dt']), ('t_end', tree.attrs['t_end']), ('steps', obs['steps']), ('read.t_end', tree.read.get('t_end')), ('assumed', ' '.join(sorted(tree.assumed)) or None)])}/>")
    lines.append(f"  <observe{_attrs([('energy.start', obs['energy']['start']), ('energy.end', obs['energy']['end'])])}>")
    for bid, o in obs["bodies"].items():
        pairs = [("id", bid), ("position", o["position"]), ("velocity", o["velocity"]), ("z_max", o["z_max"]), ("t_z_max", o["t_z_max"])]
        fc = o.get("first_contact")
        if fc:
            pairs += [("first_contact.t", fc["t"]), ("first_contact.with", fc["with"]), ("first_contact.speed", fc["speed"]), ("first_contact.range", fc["range"])]
        pairs += [("period", o.get("period")), ("submerged", o.get("submerged"))]
        lines.append(f"    <body{_attrs(pairs)}/>")
    for e in obs["events"]:
        lines.append(f"    <contact{_attrs([('t', e['t']), ('a', e['a']), ('b', e['b']), ('speed', e['speed'])])}/>")
    lines.append("  </observe>")
    lines.append(f"  <unread>{escape(' '.join(unread))}</unread>")
    lines.append("</universe>")
    return "\n".join(lines) + "\n"


def imagine(text: str):
    """READ text, WRITE its ObjectTree(MECHANICS), run it; return (blueprint, tree, observations, unread)."""
    tree, unread = read(text)
    errs = validate(tree)
    if errs:
        raise ValueError("ill-formed tree: " + "; ".join(errs))
    obs, _ = simulate(tree)
    return render(tree, obs, unread), tree, obs, unread
