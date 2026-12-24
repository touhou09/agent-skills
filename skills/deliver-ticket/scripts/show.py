#!/usr/bin/env python3
"""Print code for many places at once: show.py path::symbol path:120-180 path:40 name ...  (run in the repo root)

A range opens the Python functions it touches whole; a bare name gives its definitions and uses in tracked files.
show.py --log <exit code> <file>: the failures and the end of a check's log; exits with that code.
"""
from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

PER, TOTAL = 150, 28000  # lines per place, characters per call: the Bash tool saves 30000 or more to a file
FAILED = re.compile(r"fail|error|exception|traceback|panic|not ok|[✕✗✖]", re.I)


def parse(lines: list[str]) -> ast.Module:
    try:
        return ast.parse("\n".join(lines))
    except (SyntaxError, ValueError):  # not valid Python: the text lookup still works
        return ast.Module([], [])


def span(path: Path, lines: list[str], sym: str, use: bool = True) -> tuple[int, int] | None:
    if path.suffix == ".py":
        parts, body = sym.split("."), parse(lines).body
        hit = None
        for i, name in enumerate(parts):
            pool = [n for n in (body if i else ast.walk(ast.Module(body, []))) if not isinstance(n, ast.alias)]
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


def widen(path: Path, lines: list[str], a: int, b: int) -> tuple[int, int]:
    """Grow a range to the whole Python functions at its two ends, unless that passes the cap per place."""
    if path.suffix == ".py":
        for n in ast.walk(parse(lines)):  # outer functions come first, so the largest that fits wins
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                top = min([n.lineno, *(d.lineno for d in n.decorator_list)])
                if top <= b and n.end_lineno >= a and (top < a or n.end_lineno > b):
                    lo, hi = min(a, top), max(b, n.end_lineno)
                    if hi - lo < PER:
                        a, b = lo, hi
    return a, b


class Printer:
    def __init__(self) -> None:
        self.left, self.seen, self.rc = TOTAL, set(), 0

    def say(self, text: str) -> None:
        self.left -= len(text) + 1
        print(text)

    def place(self, path: Path, lines: list[str], a: int, b: int) -> None:
        a, b = max(1, a), min(b, len(lines))
        want = {(str(path), i) for i in range(a, b + 1)}
        if want and want <= self.seen:
            self.say(f"### {path}:{a}-{b}: already shown")
            return
        rows = [f"{i}\t{lines[i - 1]}\n" for i in range(a, min(b, a + PER - 1) + 1)]
        room = self.left - 200  # its header
        if sum(map(len, rows)) > room:
            room -= 1000  # a place cut here leaves room for small ones after it
        out = []
        for i, row in enumerate(rows, a):
            if len(row) > room:
                break
            room -= len(row)
            self.left -= len(row)
            self.seen.add((str(path), i))
            out.append(row)
        if want and not out:
            self.say(f"### {path}:{a}-{b}: skipped, the output is full; open it in another call")
            return
        end = a + len(out) - 1
        self.say(f"### {path}:{a}-{b}" + (f" (shown to {end})" if end < b else ""))
        print("".join(out), end="")

    def name(self, sym: str) -> None:
        found = subprocess.run(["git", "grep", "-nIwFz", "--no-column", "-e", sym.split(".")[-1]], capture_output=True, text=True,
                               errors="replace")
        if found.returncode > 1:  # 1 = no match
            self.say(f"### {sym}: search failed: {found.stderr.strip()[:300]}")
            self.rc = 1
            return
        hits = [h.split("\0", 2) for h in found.stdout.split("\n") if h.count("\0") >= 2]
        if not hits:
            self.say(f"### {sym}: no such name in tracked files")
            return
        inside, more = set(), []
        for f in dict.fromkeys(h[0] for h in hits):
            path = Path(f)
            if path.suffix in {".md", ".txt", ".json"} or not path.is_file():
                continue
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            if at := span(path, lines, sym, use=False):
                if self.left < 2000:  # room for the uses
                    more.append(f"{f}:{at[0]}")
                    continue
                self.place(path, lines, *at)
                inside |= {(f, str(i)) for i in range(at[0], at[1] + 1) if (str(path), i) in self.seen}
        if more:
            self.say(f"### {len(more)} more definitions of {sym}: {' '.join(more)[:500]}")
        uses = [f"{f}:{n}:{text[:200]}" for f, n, text in hits if (f, n) not in inside]
        shown = uses[:40]
        while shown and sum(len(x) + 1 for x in shown) > self.left:
            shown.pop()
        cut = f" (first {len(shown)} of {len(uses)})" if len(shown) < len(uses) else ""
        self.say("\n".join([f"### uses of {sym}{cut}:", *shown]))


def log(code: str, file: str) -> int:
    rc, path = int(code), Path(file)
    if not path.is_file():
        print(f"exit {rc}: not run, no log at {file}")
        return rc or 1
    lines = [x[:300] for x in path.read_text(encoding="utf-8", errors="replace").splitlines()]
    print(f"exit {rc}, {len(lines)} log lines: {file}")
    tail = max(0, len(lines) - (30 if rc else 8))
    if rc:
        near = sorted({j for i, x in enumerate(lines[:tail]) if FAILED.search(x) for j in range(i, min(i + 4, tail))})
        print("\n".join(f"{i + 1}\t{lines[i]}" for i in near[:60])[:6000])
    print("...", "\n".join(lines[tail:])[-5000:], sep="\n")
    return rc


if __name__ == "__main__":
    if sys.argv[1:2] == ["--log"]:
        sys.exit(log(*sys.argv[2:4]))
    printer = Printer()
    refs = sys.argv[1:]
    for n, ref in enumerate(refs):
        if printer.left < 800:
            print(f"### {len(refs) - n} places not shown, the output is full; open them in another call:",
                  " ".join(refs[n:])[:800])
            break
        m = re.fullmatch(r"(.+?)(?:::(.+)|:(\d+)(?:-(\d+))?)", ref)
        if not m and re.fullmatch(r"[\w$.]+", ref) and not ("." in ref and Path(ref).is_file()):
            printer.name(ref)
            continue
        path = Path(m[1]) if m else None
        if not path or not path.is_file():
            printer.say(f"### {ref}: no such place")
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        if m[2]:
            at = span(path, lines, m[2])
        else:
            a, b = int(m[3]), int(m[4] or m[3])
            at = widen(path, lines, a, b)
            if not m[4] and at == (a, b):  # one line outside a function
                at = a - 15, b + 15
        if not at:
            printer.say(f"### {ref}: symbol not found")
            continue
        printer.place(path, lines, *at)
    sys.exit(printer.rc)
