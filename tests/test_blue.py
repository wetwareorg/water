import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from water import blue, imagine
from water.read import read
from water.tree import _physics

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = sorted((ROOT / "examples").glob("*/prompt.txt"))
EXAMPLE = ROOT / "examples/drop/scratchpad.blue"
LEAN = os.environ.get("WATER_BLUE") or str(ROOT / "lean/.lake/build/bin/water-blue")
EDITS = ['set ball.mass 3 "3 kg"', 'set ground.material.restitution 0.9 "a bouncier floor"']


def water(*args, **kw):
    return subprocess.run([sys.executable, "-m", "water", *args], capture_output=True, text=True, cwd=ROOT, **kw)


def scratchpad(path):
    """How examples/drop/scratchpad.blue is made: read, think, read again."""
    for args in (("read", path, (ROOT / "examples/drop/prompt.txt").read_text()), ("think", path, *EDITS),
                 ("read", path, (ROOT / "examples/moon/prompt.txt").read_text())):
        r = water("blue", *args)
        assert r.returncode == 0, r.stderr


def logged(text):
    tree, unread = read(text)
    lines = [f"read {blue._j(text)}"] + blue.think(tree, unread)
    return tree, unread, lines + [blue.commit(lines)]


class BlueTest(unittest.TestCase):
    def test_verbs_replay_to_the_tree(self):
        """The tree is nothing but the fold of its verbs, provenance included."""
        for p in PROMPTS:
            tree, unread, lines = logged(p.read_text().strip())
            s = blue.replay(lines)
            self.assertEqual(s.tree.to_json(), tree.to_json(), p.parent.name)
            self.assertEqual(s.unread, unread)
            self.assertEqual(blue.check(lines), [])

    def test_blueprint_is_imagine(self):
        with tempfile.TemporaryDirectory() as t:
            for p in PROMPTS:
                f = str(Path(t) / f"{p.parent.name}.blue")
                r = water("blue", "read", f, p.read_text())
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout, (p.parent / "universe.xml").read_text(), p.parent.name)

    def test_example_is_current(self):
        with tempfile.TemporaryDirectory() as t:
            f = str(Path(t) / "scratchpad.blue")
            scratchpad(f)
            self.assertEqual(Path(f).read_text(), EXAMPLE.read_text())
        self.assertEqual(water("blue", "check", str(EXAMPLE)).stdout, f"{EXAMPLE}: ok\n")

    def test_changing_any_earlier_line_breaks_later_writes(self):
        lines = blue.load(EXAMPLE)
        ws = [i for i, l in enumerate(lines) if l.startswith("write")]
        for i, line in enumerate(lines):
            if line.startswith("write"):
                continue
            changed = lines[:i] + [line + " "] + lines[i + 1:]
            errs = blue.check(changed)
            for w in ws:
                if w > i:
                    self.assertIn(f"line {w + 1}: log does not match lines 1-{w}; an earlier line was changed", errs)

    def test_appending_keeps_earlier_writes(self):
        """Python side of Lean `Water.Blue.append_keeps_commits`."""
        lines = blue.load(EXAMPLE)
        more = lines + ["drop ball", "unread \"quokka\""]
        self.assertEqual(blue.check(more), [])
        self.assertEqual([(i, t.to_json()) for i, t in blue.writes(more)], [(i, t.to_json()) for i, t in blue.writes(lines)])

    def test_edits_are_appended(self):
        lines = blue.load(EXAMPLE)
        s = blue.replay(lines[: [i for i, l in enumerate(lines) if l.startswith("write")][1] + 1])
        ball = next(b for b in s.tree.children if b.id == "ball")
        self.assertEqual((ball.attrs["mass"], ball.read["mass"]), (3, "3 kg"))
        self.assertNotIn("restitution", next(n for n in s.tree.walk() if n.id == "ground.material").assumed)

    def test_cli_write_and_refusals(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "u.blue"
            self.assertEqual(water("blue", "read", str(f), "A 2 kg steel ball is dropped from 10 m.").returncode, 0)
            before = f.read_text()
            for bad in ('set ball.mass -1 "minus one"', "set nobody.mass 1 \"x\"", 'read "again"', "make body"):
                r = water("blue", "think", str(f), bad)
                self.assertEqual(r.returncode, 1, bad)
                self.assertEqual(f.read_text(), before, bad)
            with f.open("a") as fh:
                fh.write('set ball.position [0,0,20] "from 20 m"\n')
            r = water("blue", "write", str(f))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('z_max="20"', r.stdout)
            self.assertTrue(f.read_text().splitlines()[-1].startswith("write tree=sha256:"))
            n = len(f.read_text().splitlines())
            self.assertEqual(water("blue", "write", str(f)).returncode, 0)
            self.assertEqual(len(f.read_text().splitlines()), n)
            f.write_text(f.read_text().replace('"SI"', '"US"', 1))
            self.assertEqual(water("blue", "write", str(f)).returncode, 1)
            r = water("blue", "check", str(f))
            self.assertEqual(r.returncode, 1)
            self.assertIn("an earlier line was changed", r.stdout)

    def test_cli_refuses_without_touching_the_file(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "u.blue"
            r = water("blue", "think", str(f), "make universe u", "fix u.dt 0.01", "fix u.t_end 1", "fix u.gravity [0,0,-9.81]")
            self.assertEqual(r.returncode, 1)
            self.assertIn("no blueprint", r.stderr)
            self.assertFalse(f.exists())
            self.assertEqual(water("blue", "read", str(f), "A 2 kg steel ball is dropped from 10 m.").returncode, 0)
            before = f.read_bytes()
            r = water("blue", "think", str(f), 'fix ball.position [\n0,\n0,\n20]')
            self.assertEqual(r.returncode, 1)
            self.assertIn("one line", r.stderr)
            self.assertEqual(f.read_bytes(), before)
            f.write_bytes(before.replace(b"\n", b"\r\n", 1))
            self.assertEqual(water("blue", "check", str(f)).returncode, 1)
            f.write_bytes(before.replace(b'"SI"', b'"US"', 1))
            tampered = f.read_bytes()
            r = water("blue", "think", str(f), 'set ball.mass 3 "3 kg"')
            self.assertEqual(r.returncode, 1)
            self.assertIn("an earlier line was changed", r.stderr)
            self.assertEqual(f.read_bytes(), tampered)

    def test_assume_replaces_read_words(self):
        _, _, lines = logged("A 2 kg steel ball is dropped from 10 m onto a wooden floor.")
        ball = next(n for n in blue.replay(lines + ["assume ball.mass 5"]).tree.walk() if n.id == "ball")
        self.assertNotIn("mass", ball.read)
        self.assertIn("mass", ball.assumed)

    def test_check_missing_file(self):
        r = water("blue", "check", "/nonexistent/u.blue")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no such file", r.stdout)

    def test_check_after_a_bad_line_or_file(self):
        _, _, lines = logged("A 2 kg steel ball is dropped from 10 m onto a wooden floor.")
        lines += ['set ball.mass 3 "3 kg"']
        lines.append(blue.commit(lines))
        lines[3] = "jump"
        errs = blue.check(lines)
        self.assertIn("unknown verb", errs[0])
        self.assertEqual(sum("an earlier line was changed" in e for e in errs), 2)
        with tempfile.TemporaryDirectory() as t:
            cut, good = Path(t) / "cut.blue", Path(t) / "good.blue"
            cut.write_text("make universe u")
            latin = Path(t) / "latin.blue"
            latin.write_bytes(b'read "caf\xe9"\n')
            good.write_text(EXAMPLE.read_text())
            r = water("blue", "check", str(cut), str(latin), str(good))
            self.assertEqual(r.returncode, 1)
            self.assertIn("does not end with a newline", r.stdout)
            self.assertIn(f"{latin}: not UTF-8", r.stdout)
            self.assertIn(f"{good}: ok", r.stdout)

    def test_bad_lines(self):
        for line, msg in (("jump ball", "unknown verb"), ("fix ball", "is not <id>.<attr>"), ('read "a" "b"', "one JSON string"),
                          ("make shape s.shape nowhere", "the first node made is the root"),
                          ('fix u.id "v"', "not an attribute"), ("assume u.assumed []", "not an attribute"), ("make universe\tu", "make <kind> <id>"), ('read "a""b"', "a space must follow"), ("read NaN", "not JSON"), ("fix u.2d true", "not an attribute name"), ('fix u.text "x"', "not an attribute")):
            with self.assertRaises(blue.BlueError) as e:
                blue.replay([line])
            self.assertIn(msg, str(e.exception))

    @unittest.skipUnless(Path(LEAN).exists(), "build lean/ (lake build) or set WATER_BLUE")
    def test_lean_replays_the_same_trees(self):
        with tempfile.TemporaryDirectory() as t:
            files = [EXAMPLE]
            for p in PROMPTS:
                f = Path(t) / f"{p.parent.name}.blue"
                f.write_text("".join(l + "\n" for l in logged(p.read_text().strip())[2]))
                files.append(f)
            edited = Path(t) / "edited.blue"
            edited.write_text((ROOT / "examples/drop/scratchpad.blue").read_text())
            r = water("blue", "think", str(edited), "drop ball", "make body cube", 'set cube.name "cube" "a cube"',
                      "fix cube.static false", "assume cube.mass 1", "fix cube.position [0,0,1]", "fix cube.velocity [0,0,0]",
                      "make shape cube.shape cube", 'fix cube.shape.type "box"', "fix cube.shape.size [0.1,0.1,0.1]")
            self.assertEqual(r.returncode, 0, r.stderr)
            files.append(edited)
            r = subprocess.run([LEAN, *map(str, files)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            got = [l.split("\t") for l in r.stdout.splitlines()]
            want = [(f"{f}:{i}", _physics(tree.to_json())) for f in files for i, tree in blue.writes(blue.load(f))]
            self.assertEqual([(loc, json.loads(js)) for loc, js in got], want)


if __name__ == "__main__":
    unittest.main()
