#!/usr/bin/env python3
"""One read-only Codex review in one call: review.py <out-dir> <name> <prompt>

Prints `result: <path>` and the findings (exit 0), or INCONCLUSIVE and the log tail (exit 1).
stdin is closed (codex exec hangs on an open one); the out-dir is resolved because
`codex exec -o` fails with 'Not a directory' through a symlink; each call takes a fresh
<name>-<n> so it never prints an earlier result. Each run also appends one line to <out-dir>/reviews.jsonl
(round, head, verdict, findings per severity). `head` is this checkout's and `dirty` its uncommitted changes, so run it in
the checkout under review; exit_code is codex's own, null when codex never ran.
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

LEVELS = {"p0": "p1", "p1": "p1", "blocker": "p1", "must": "p1", "critical": "p1", "high": "p1",
          "p2": "p2", "should": "p2", "medium": "p2", "p3": "p3", "nit": "p3", "low": "p3"}
WORDS = "|".join(LEVELS)
# ponytail: one label a line, so a finding that repeats its severity on a second line counts twice, and a "## P1"
# heading over a list counts once. Ask the reviewer for JSON if these counts ever decide anything.
LABEL = re.compile(rf"""\[({WORDS})\]                           # [P1] anywhere in the line
    |^[\s>#*|\-\d.)]*(?:severity\W+)?[*`(]*(?:(p[0-3])\b   # or a line that opens with P1
    |({WORDS})(?:[*`):|]|\s+[-\u2013\u2014]\s|\s*$))""", re.I | re.X)  # or with a word closed like a label: "must:"
NONE = re.compile(r"[\W_]*(?:(?:findings?|issues?)\W*)?(?:0|none|no)(?:\s+(?:findings?|issues?))?\W*", re.I)  # "P1: 0"
# The review's own verdict: a labelled one, or a line that opens with it. "- PASS: unit tests" is one check's result.
VERDICT = re.compile(r"""^(?:\W*(?i:verdict)\W+|(?!\s*[-*+]\s|PASS\W*:)[^\w\n]*(?=PASS)|\W*(?=CHANGES))
    (PASS|CHANGES[_ ]REQUESTED)(?:\W*$|\W*[.:,(\u2013\u2014-])""", re.M | re.X)


def judge(text):
    """(verdict, findings per severity) of a review's text."""
    counts = {"p1": 0, "p2": 0, "p3": 0}
    for line in text.splitlines():
        m = LABEL.search(line)
        if m and not NONE.fullmatch(line[m.end():]):
            counts[LEVELS[(m[1] or m[2] or m[3]).lower()]] += 1
    said = set(VERDICT.findall(text))
    if counts["p1"] or said - {"PASS"}:
        return "CHANGES_REQUESTED", counts
    if said:
        return "PASS", counts
    return "CHANGES_REQUESTED" if counts["p2"] else "UNKNOWN", counts


def git(*args):
    try:
        p = subprocess.run(["git", *args], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    except OSError:
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def log_run(out, n, name, tree, rc, text, result):
    """One reviews.jsonl line; `text` is None for an inconclusive run. A failed write never costs the review."""
    verdict, counts = judge(text or "")
    row = {"timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "round": n, "name": name, **tree,
           "exit_code": rc, "status": "inconclusive" if text is None else "ok", "verdict": verdict, "counts": counts,
           "result": str(result)}
    try:
        with open(out / "reviews.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as e:
        print(f"reviews.jsonl not written: {e}", file=sys.stderr)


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
    # Before the run: a commit made meanwhile was not reviewed.
    tree = {"head": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--untracked-files=no"))}
    with log:
        try:
            rc = subprocess.run(["codex", "exec", "-s", "read-only", "-o", str(result), "--", prompt],
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT).returncode
        except OSError as e:  # missing, or not executable
            log_run(out, n, name, tree, None, None, result)
            print(f"INCONCLUSIVE: codex did not start ({e.strerror}); log {log.name}")
            return 1
    text = result.read_text() if result.exists() else ""
    ok = rc == 0 and bool(text.strip())
    log_run(out, n, name, tree, rc, text if ok else None, result)
    if ok:
        print(f"result: {result}\n{text}", end="")
        return 0
    tail = (out / f"{name}-{n}.log").read_text().splitlines()[-20:]
    print(f"INCONCLUSIVE: codex exit {rc}, {'empty' if not text.strip() else 'has'} result; log {log.name}", *tail, sep="\n")
    return 1


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__.splitlines()[0])
    sys.exit(main(*sys.argv[1:]))
