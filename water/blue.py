"""`.blue`: the immutable scratchpad of a universe.

A `.blue` file is an append-only log of verbs, one per line. Replaying the verbs
is the only way to get the ObjectTree, so nouns exist only because a verb made them.

    read   "<text>"                     READ: start a new universe from natural language
    make   <kind> <id> [<parent>]       THINK: make a node (parent defaults to universe)
    set    <id>.<attr> <json> "<words>" THINK: an attribute read from words
    assume <id>.<attr> <json>           THINK: an attribute taken as a default
    fix    <id>.<attr> <json>           THINK: a structural attribute implied by the scene
    drop   <id>                         THINK: remove a node and its children
    unread "<word>"                     THINK: a word the reader could not use
    write  tree=sha256:… log=sha256:…   WRITE: commit the replayed tree and every line above

`log` is the sha256 of the file's bytes before the `write` line, so changing any
earlier line breaks every later `write`. Edit a universe by appending verbs.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field

from .tree import Node, tree_id, validate

THINK = ("make", "set", "assume", "fix", "drop", "unread")
VERBS = ("read",) + THINK + ("write",)
ATTR_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
WRITE_RE = re.compile(r"tree=(sha256:[0-9a-f]{64}) log=(sha256:[0-9a-f]{64})")
def _no_constant(c):
    raise BlueError(f"{c} is not JSON")


_dec = json.JSONDecoder(parse_constant=_no_constant)


def _j(v) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def _json_args(s: str) -> list:
    out, i = [], 0
    while i < len(s):
        if s[i] == " ":
            i += 1
            continue
        v, i = _dec.raw_decode(s, i)
        if i < len(s) and s[i] != " ":
            raise BlueError(f"a space must follow {s[:i]!r}")
        out.append(v)
    return out


def think(tree: Node, unread: list[str]) -> list[str]:
    """The verbs whose replay is `tree`: make each node, then give each attribute."""
    lines = []

    def emit(n: Node, parent: str | None):
        lines.append(f"make {n.kind} {n.id}" + (f" {parent}" if parent and parent != "universe" else ""))
        for k, v in n.attrs.items():
            if k in n.read:
                lines.append(f"set {n.id}.{k} {_j(v)} {_j(n.read[k])}")
            elif k in n.assumed:
                lines.append(f"assume {n.id}.{k} {_j(v)}")
            else:
                lines.append(f"fix {n.id}.{k} {_j(v)}")
        for c in n.children:
            emit(c, n.id)

    emit(tree, None)
    return lines + [f"unread {_j(w)}" for w in unread]


def log_hash(lines: list[str]) -> str:
    return "sha256:" + hashlib.sha256("".join(l + "\n" for l in lines).encode()).hexdigest()


@dataclass
class State:
    tree: Node | None = None
    text: str = ""
    unread: list = field(default_factory=list)


class BlueError(ValueError):
    pass


def _find(root: Node | None, nid: str, parent: Node | None = None):
    """The first node with id `nid` in preorder, and its parent."""
    if root is None:
        return None, None
    if root.id == nid:
        return root, parent
    for c in root.children:
        n, p = _find(c, nid, root)
        if n is not None:
            return n, p
    return None, None


def _target(s: State, path: str) -> tuple[Node, str]:
    nid, dot, key = path.rpartition(".")
    if not dot or not nid or not key:
        raise BlueError(f"{path!r} is not <id>.<attr>")
    if not ATTR_RE.fullmatch(key):
        raise BlueError(f"{key!r} is not an attribute name ([A-Za-z_][A-Za-z0-9_]*)")
    if key in ("id", "assumed", "text"):
        raise BlueError(f"{key} is not an attribute; it is part of every node")
    n, _ = _find(s.tree, nid)
    if n is None:
        raise BlueError(f"no node {nid}")
    return n, key


def step(s: State, line: str) -> State:
    """Apply one verb. `write` does not change the state; `check` verifies it."""
    verb, _, rest = line.partition(" ")
    if verb not in VERBS:
        raise BlueError(f"unknown verb {verb!r}")
    if verb == "write":
        return s
    if verb in ("read", "unread"):
        args = _json_args(rest)
        if len(args) != 1 or not isinstance(args[0], str):
            raise BlueError(f"{verb} takes one JSON string")
        if verb == "read":
            return State(text=args[0])
        s.unread.append(args[0])
        return s
    if verb == "make":
        parts = [w for w in rest.split(" ") if w]
        if len(parts) not in (2, 3):
            raise BlueError("make <kind> <id> [<parent>]")
        kind, nid = parts[:2]
        n = Node(kind, nid)
        if s.tree is None:
            if len(parts) == 3:
                raise BlueError("the first node made is the root; it has no parent")
            n.read["text"] = s.text
            s.tree = n
            return s
        parent, _ = _find(s.tree, parts[2] if len(parts) == 3 else s.tree.id)
        if parent is None:
            raise BlueError(f"no parent {parts[2]}")
        parent.children.append(n)
        return s
    if verb == "drop":
        nid = rest
        n, parent = _find(s.tree, nid)
        if n is None:
            raise BlueError(f"no node {nid}")
        if parent is None:
            s.tree = None
        else:
            parent.children.remove(n)
        return s
    path, _, rest = rest.partition(" ")
    n, key = _target(s, path)
    args = _json_args(rest)
    if verb == "set":
        if len(args) != 2 or not isinstance(args[1], str):
            raise BlueError('set <id>.<attr> <json> "<words>"')
        n.set(key, args[0], args[1])
    else:
        if len(args) != 1:
            raise BlueError(f"{verb} <id>.<attr> <json>")
        if verb == "assume":
            n.read.pop(key, None)
            n.set(key, args[0])
        else:
            n.fix(key, args[0])
    return s


def replay(lines: list[str]) -> State:
    s = State()
    for i, line in enumerate(lines, 1):
        try:
            s = step(s, line)
        except (BlueError, json.JSONDecodeError) as e:
            raise BlueError(f"line {i}: {e}") from None
    return s


def commit(lines: list[str]) -> str:
    """The `write` line for `lines`: the replayed tree must be well formed."""
    s = replay(lines)
    if s.tree is None:
        raise BlueError("nothing to write: no tree")
    errs = validate(s.tree)
    if errs:
        raise BlueError("ill-formed tree: " + "; ".join(errs))
    return f"write tree={tree_id(s.tree)} log={log_hash(lines)}"


def check(lines: list[str]) -> list[str]:
    """Every `write` must commit exactly the lines above it and the tree they replay to."""
    errs = []
    s = State()
    for i, line in enumerate(lines, 1):
        if s is not None:
            try:
                s = step(s, line)
            except (BlueError, json.JSONDecodeError) as e:
                errs.append(f"line {i}: {e}")
                s = None
        if not line.startswith("write"):
            continue
        m = WRITE_RE.fullmatch(line[len("write "):])
        if not m:
            errs.append(f"line {i}: write needs tree=sha256:… log=sha256:…")
            continue
        if m[2] != log_hash(lines[: i - 1]):
            errs.append(f"line {i}: log does not match lines 1-{i - 1}; an earlier line was changed")
        if s is None:
            continue
        if s.tree is None:
            errs.append(f"line {i}: write with no tree")
            continue
        errs += [f"line {i}: {e}" for e in validate(s.tree)]
        if m[1] != tree_id(s.tree):
            errs.append(f"line {i}: tree is {tree_id(s.tree)}, not {m[1]}")
    return errs


def writes(lines: list[str]) -> list[tuple[int, Node]]:
    """(line number, replayed tree) at each `write`."""
    out, s = [], State()
    for i, line in enumerate(lines, 1):
        s = step(s, line)
        if line.startswith("write"):
            out.append((i, Node.from_json(s.tree.to_json())))
    return out


def load(path) -> list[str]:
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
    except FileNotFoundError:
        return []
    except UnicodeDecodeError as e:
        raise BlueError(f"{path}: not UTF-8 ({e.reason} at byte {e.start})") from None
    if text and not text.endswith("\n"):
        raise BlueError(f"{path}: does not end with a newline")
    return text.split("\n")[:-1] if text else []


def append(path, new: list[str]) -> None:
    with open(path, "a", encoding="utf-8", newline="") as fh:
        fh.write("".join(l + "\n" for l in new))


def _blueprint(s: State) -> str:
    from .blueprint import render
    from .mechanics import simulate

    obs, _ = simulate(s.tree)
    return render(s.tree, obs, s.unread)


def register(sub) -> None:
    b = sub.add_parser("blue", help="the .blue scratchpad: an append-only read-think-write log of verbs")
    v = b.add_subparsers(dest="verb", required=True)
    r = v.add_parser("read", help='append `read "<text>"` and the verbs the reader thinks, then write')
    r.add_argument("file")
    r.add_argument("text", nargs="?", help="scene description (default: stdin)")
    t = v.add_parser("think", help="append verbs (make, set, assume, fix, drop, unread), then write")
    t.add_argument("file")
    t.add_argument("lines", nargs="+", metavar="VERB")
    w = v.add_parser("write", help="commit lines appended by hand and print the blueprint")
    w.add_argument("file")
    c = v.add_parser("check", help="verify every write against the lines above it")
    c.add_argument("files", nargs="+")


def run(a, stdin) -> int:
    import sys

    from .read import read

    if a.verb == "check":
        bad = 0
        for f in a.files:
            try:
                errs = check(load(f)) if os.path.exists(f) else ["no such file"]
            except BlueError as e:
                errs = [str(e).removeprefix(f"{f}: ")]
            for e in errs:
                print(f"{f}: {e}")
            if not errs:
                print(f"{f}: ok")
            bad += bool(errs)
        return 1 if bad else 0
    try:
        lines = load(a.file)
        errs = check(lines)
        if errs:
            raise BlueError("; ".join(errs))
        if a.verb == "read":
            text = (a.text if a.text is not None else stdin.read()).strip()
            tree, unread = read(text)
            new = [f"read {_j(text)}"] + think(tree, unread)
        elif a.verb == "think":
            new = [l.strip() for l in a.lines]
            for l in new:
                if "\n" in l or "\r" in l:
                    raise BlueError(f"{l!r}: a verb is one line")
                if l.partition(" ")[0] not in THINK:
                    raise BlueError(f"{l!r}: think takes {', '.join(THINK)}")
        else:
            new = []
        if new or not lines or not lines[-1].startswith("write"):
            new.append(commit(lines + new))
        try:
            out = _blueprint(replay(lines + new))
        except (KeyError, ValueError) as e:
            raise BlueError(f"no blueprint: {e}") from None
        append(a.file, new)
        sys.stdout.write(out)
    except BlueError as e:
        print(f"{a.file}: {e}", file=sys.stderr)
        return 1
    return 0
