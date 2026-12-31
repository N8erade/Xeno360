"""Finds the parts of the C library that the SDK has to be told about, by the instructions it leaves as comments."""
from __future__ import annotations

import re
from pathlib import Path

from .mend import COPIES

FUNCTION = re.compile(r"^DEFINE_REX_FUNC\(sub_([0-9A-F]{8})\) \{$", re.M)
COMMENT = re.compile(r"^\t// (.*)$", re.M)
LOAD_FIRST = re.compile(r"// lfd f14,0\(r\d+\)")
LOAD_LAST = re.compile(r"// lfd f31,136\(r\d+\)")


def scan(generated: Path) -> dict:
    """setjmp and longjmp of the C library, with which a game's scripts recover from errors."""
    saves, restores = [], []
    for path in sorted(generated.glob("*_recomp.*.cpp")):
        text = path.read_text("utf-8", "replace").partition(COPIES)[0]
        if "f14,0(r" not in text:
            continue
        starts = list(FUNCTION.finditer(text))
        for index, match in enumerate(starts):
            body = text[match.end():starts[index + 1].start() if index + 1 < len(starts) else len(text)]
            if "// stfd f14,0(r3)" in body and "// stfd f31,136(r3)" in body and "// mfcr " in body:
                saves.append(match[1])
            elif LOAD_FIRST.search(body) and LOAD_LAST.search(body):
                restores.append(match[1])
    if len(saves) == 1 and len(restores) == 1:      # anything else is a guess, so leave it alone
        return {"setjmp": saves[0], "longjmp": restores[0]}
    return {}
