#!/usr/bin/env python3
"""One read-only Codex review in one call: review.py <out-dir> <name> <prompt>

Prints `result: <path>` and the findings (exit 0), or INCONCLUSIVE and the log tail (exit 1).
stdin is closed (codex exec hangs on an open one); the out-dir is resolved because
`codex exec -o` fails with 'Not a directory' through a symlink; each call takes a fresh
<name>-<n> so it never prints an earlier result.
"""
import os
import subprocess
import sys
from pathlib import Path


def main(out_dir: str, name: str, prompt: str) -> int:
    if not out_dir or not os.path.isdir(out_dir):  # realpath("") is the cwd: an unset $OUT would write there
        print(f"INCONCLUSIVE: out-dir {out_dir!r} is not a folder")
        return 1
    out = Path(os.path.realpath(out_dir))
    n = 1
    while True:
        if (out / f"{name}-{n}.md").exists():  # a kept result without its log
            n += 1
            continue
        try:
            log = open(out / f"{name}-{n}.log", "x")
            break
        except FileExistsError:
            n += 1
    result = out / f"{name}-{n}.md"
    with log:
        try:
            rc = subprocess.run(["codex", "exec", "-s", "read-only", "-o", str(result), "--", prompt],
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT).returncode
        except FileNotFoundError:
            print(f"INCONCLUSIVE: codex not found on PATH; log {log.name}")
            return 1
    text = result.read_text() if result.exists() else ""
    if rc == 0 and text.strip():
        print(f"result: {result}\n{text}", end="")
        return 0
    tail = (out / f"{name}-{n}.log").read_text().splitlines()[-20:]
    print(f"INCONCLUSIVE: codex exit {rc}, {'empty' if not text.strip() else 'has'} result; log {log.name}", *tail, sep="\n")
    return 1


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__.splitlines()[0])
    sys.exit(main(*sys.argv[1:]))
