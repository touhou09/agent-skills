#!/usr/bin/env python3
"""Check that every `path` and `path::symbol` in a work map exists. Usage: check_map.py <repo> <map.md>..."""
import re
import sys
from pathlib import Path

LIMIT = 6000  # characters per area file: a worker reads it on every step


def check(repo: Path, text: str) -> list[str]:
    bad = []
    for ref in re.findall(r"`([\w./-]+\.\w+(?:::[^`]+)?)`", text):
        path, _, symbol = ref.partition("::")
        if "/" not in path:
            continue
        file = repo / path
        if not file.is_file():
            bad.append(f"no file: {path}")
        elif symbol and not re.search(rf"(?<!\w){re.escape(symbol)}(?!\w)", file.read_text(encoding="utf-8")):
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
