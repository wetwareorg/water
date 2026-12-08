"""`water imagine "<text>"` prints <universe>BLUEPRINT</universe>; `water flow "<text>" "<goal>"` steers it first."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .blueprint import imagine
from .flow import flow
from .mechanics import simulate
from .tree import Node, validate
from .verse import to_verse


def _write(out: Path, text: str, tree: Node, xml: str):
    (out / "prompt.txt").write_text(text.strip() + "\n")
    (out / "tree.json").write_text(json.dumps(tree.to_json(), indent=1, ensure_ascii=False) + "\n")
    (out / "universe.xml").write_text(xml)
    (out / "universe.verse").write_text(to_verse(tree))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="water")
    sub = p.add_subparsers(dest="cmd", required=True)
    im = sub.add_parser("imagine", help="READ natural language, WRITE ObjectTree(MECHANICS), return <universe>BLUEPRINT</universe>")
    im.add_argument("text", nargs="?", help="scene description (default: stdin)")
    im.add_argument("--out", type=Path, help="also write tree.json, universe.xml and universe.verse into this directory")
    im.add_argument("--trace", type=Path, help="write a CSV of sampled positions")
    im.add_argument("--every", type=int, default=10, help="trace every N steps")
    fl = sub.add_parser("flow", help="TYPE 2: imagine the scene, then search its universe for one that meets a natural-language goal")
    fl.add_argument("text", help="scene description")
    fl.add_argument("goal", help='steering goal, e.g. "Choose the angle so it lands 30 m away."')
    fl.add_argument("--out", type=Path, help="also write prompt.txt, steer.txt, tree.json, universe.xml and universe.verse into this directory")
    ck = sub.add_parser("check", help="validate tree.json files")
    ck.add_argument("files", nargs="+", type=Path)
    a = p.parse_args(argv)
    if a.cmd == "check":
        bad = 0
        for f in a.files:
            errs = validate(Node.from_json(json.loads(f.read_text())))
            for e in errs:
                print(f"{f}: {e}")
            if not errs:
                print(f"{f}: ok")
            bad += bool(errs)
        return 1 if bad else 0
    if a.cmd == "flow":
        try:
            xml, tree, _, _ = flow(a.text, a.goal)
        except ValueError as e:
            print(f"water flow: {e}", file=sys.stderr)
            return 2
        sys.stdout.write(xml)
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
            (a.out / "steer.txt").write_text(a.goal.strip() + "\n")
            _write(a.out, a.text, tree, xml)
        return 0
    text = a.text if a.text is not None else sys.stdin.read()
    xml, tree, _, _ = imagine(text)
    sys.stdout.write(xml)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        _write(a.out, text, tree, xml)
    if a.trace:
        _, samples = simulate(tree, trace_every=a.every)
        with a.trace.open("w") as fh:
            fh.write("t,body,x,y,z,vx,vy,vz\n")
            for t, rows in samples:
                for bid, x, v in rows:
                    fh.write(f"{t:.6g},{bid}," + ",".join(f"{c:.9g}" for c in x + v) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
