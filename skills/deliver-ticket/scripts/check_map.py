#!/usr/bin/env python3
"""Check that every `path` and `path::symbol` in a work map exists. Usage: check_map.py <repo> <map.md>..."""
import re
import sys
from pathlib import Path

from show import span  # same symbol lookup as show.py, Class.method included; definitions only

LIMIT = 6000  # characters per area file: a worker reads it on every step


def check(repo: Path, text: str) -> list[str]:
    bad = []
    for ref in re.findall(r"`([\w./-]+(?:::[^`]+)?)`", text):
        path, _, symbol = ref.partition("::")
        if "/" not in path:
            continue
        file = repo / path
        if not (file.is_file() if symbol else file.exists()):
            bad.append(f"no file: {path}")
        elif symbol and not span(file, file.read_text(encoding="utf-8").splitlines(), symbol, use=False):
            bad.append(f"no symbol: {ref}")
    if len(text) > LIMIT:
        bad.append(f"too long: {len(text)} > {LIMIT} characters")
    return bad


if __name__ == "__main__":
    failed = False
    for name in sys.argv[2:]:
        for line in check(Path(sys.argv[1]), Path(name).read_text(encoding="utf-8")):
            failed = True
            print(f"{name}: {line}")
    sys.exit(failed)
