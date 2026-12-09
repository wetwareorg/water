"""Lex .verse files with the Verse lexer from github.com/verselang/book; fail on any error token.

usage: python tools/verse_lex.py BOOK_DIR FILE.verse...
This checks tokens only: Epic's Verse compiler is not publicly available.
"""

import importlib.util
import sys
from pathlib import Path

from pygments.token import Error


def main(book, files):
    spec = importlib.util.spec_from_file_location("verse_lexer", Path(book) / "verse_lexer" / "verse.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    lexer = mod.VerseLexer()
    bad = 0
    for f in files:
        text = Path(f).read_text()
        errs = [(i, v) for i, t, v in lexer.get_tokens_unprocessed(text) if t in Error]
        for i, v in errs[:5]:
            print(f"{f}:{text.count(chr(10), 0, i) + 1}: error token {v!r}")
        print(f"{f}: {'ok' if not errs else f'{len(errs)} error tokens'}")
        bad += bool(errs)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2:]))
