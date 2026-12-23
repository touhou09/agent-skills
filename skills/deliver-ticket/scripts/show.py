#!/usr/bin/env python3
"""Print code for many places at once: show.py path::symbol path:120-180 ...  (run in the repo root)"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

PER, TOTAL = 90, 360  # lines per place, lines per call


def span(path: Path, lines: list[str], sym: str, use: bool = True) -> tuple[int, int] | None:
    if path.suffix == ".py":
        parts, body = sym.split("."), ast.parse("\n".join(lines)).body
        hit = None
        for i, name in enumerate(parts):
            pool = body if i else list(ast.walk(ast.Module(body, [])))
            hit = next((n for n in pool if getattr(n, "name", None) == name or name in {
                getattr(t, "id", None) for t in [*getattr(n, "targets", []), getattr(n, "target", None)]}), None)
            if not hit:
                break
            body = getattr(hit, "body", [])
        if hit:
            deco = [d.lineno for d in getattr(hit, "decorator_list", [])]
            return min([hit.lineno, *deco]), hit.end_lineno
    word = rf"(?<!\w){re.escape(sym)}(?!\w)"
    define = (rf"\b(?:function\*?|const|let|var|class|interface|type|enum|def)\s+{word}"  # declared name
              rf"|^\s*(?:(?:export|default|async|static|public|private|protected|readonly)\s+)*{word}"
              rf"\s*(?:=(?!=)|\([^;]*\)\s*(?::[^;{{]*)?\{{)"  # name = ... / method(...) {
              rf"|\b(?:test|it|describe)\s*\(\s*['\"`][^'\"`]*{word}")  # test title
    start = next((i for i, x in enumerate(lines) if re.search(define, x)), None)
    if start is None:  # not a definition: show the lines around the first use, if allowed
        at = next((i for i, x in enumerate(lines) if use and re.search(word, x)), None)
        return None if at is None else (max(1, at - 3), min(len(lines), at + 12))
    depth, opened = 0, False
    for i in range(start, len(lines)):
        depth += sum(lines[i].count(c) for c in "{([") - sum(lines[i].count(c) for c in "})]")
        opened |= any(c in lines[i] for c in "{([")
        if depth <= 0 and (opened or i > start):
            return start + 1, i + 1
    return start + 1, min(len(lines), start + 40)


if __name__ == "__main__":
    left = TOTAL
    for ref in sys.argv[1:]:
        m = re.fullmatch(r"(.+?)(?:::(.+)|:(\d+)-(\d+))", ref)
        path = Path(m[1]) if m else None
        if not path or not path.is_file():
            print(f"### {ref}: no such place")
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        at = span(path, lines, m[2]) if m[2] else (int(m[3]), int(m[4]))
        if not at:
            print(f"### {ref}: symbol not found")
            continue
        a, b = at
        if left <= 0:
            print(f"### {ref}: skipped, {TOTAL} lines per call already shown")
            continue
        end = min(b, a + PER - 1, a + left - 1, len(lines))
        print(f"### {path}:{a}-{b}" + (f" (shown to {end})" if end < b else ""))
        print("\n".join(f"{i}\t{lines[i - 1]}" for i in range(a, end + 1)))
        left -= max(0, end - a + 1)
