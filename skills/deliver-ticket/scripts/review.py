#!/usr/bin/env python3
"""One read-only Codex review in one call: review.py <out-dir> <name> <prompt>

Prints `result: <path>` and the findings (exit 0), or INCONCLUSIVE and the log tail (exit 1).
stdin is closed (codex exec hangs on an open one); the out-dir is resolved because
`codex exec -o` fails with 'Not a directory' through a symlink; each call takes a fresh
<name>-<n> so it never prints an earlier result. Each run also appends one line to <out-dir>/reviews.jsonl
(round, head, verdict, findings per severity). `head` is this checkout's and `dirty` its uncommitted changes, untracked files
included (null when git cannot tell), so run it in the checkout under review with <out-dir> outside it; exit_code is codex's
own, null when codex never ran.
"""
import fcntl
import json
import os
import re
import stat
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
    |^[\s>#*|\-\d.)]*(?:[*_]*severity[\W_]+)?[*_`(]*(?:(p[0-3])(?:\b|_+(?!\w))   # or a line that opens with P1
    |({WORDS})(?:[*`):|]|_+(?!\w)|\s+[-\u2013\u2014]\s|\s*$))""", re.I | re.X)  # or with a word closed like a label: "must:"
NONE = re.compile(r"[\W_]*(?:(?:findings?|issues?)\W*)?(?:0|none|no)(?:\s+(?:findings?|issues?))?\W*", re.I)  # "P1: 0"
# A line of totals only, "P1: 0, P2: 2": not a finding itself.
TOTAL = rf"\b({WORDS})\b\W*(\d+|none|no)\b(?:\s+(?:findings?|issues?)\b)?"
TOTALS = re.compile(rf"\W*(?:{TOTAL}\W*)+", re.I)
# The review's own verdict: a labelled one, else a line that opens with it. "PASS: unit tests" is one check's result.
END = r"(PASS|CHANGES[_ ]REQUESTED)(?:\W*$|\W*[.:,(\u2013\u2014-])"
LABELLED = re.compile(rf"^\W*(?i:(?:overall|final)\s+)?(?i:verdict)\W+{END}", re.M)
BARE = re.compile(rf"^(?:(?!\s*[-+]\s|[^\w\n]*PASS[^\w\n]*:)[^\w\n]*(?=PASS)|\W*(?=CHANGES)){END}", re.M)


def judge(text):
    """(verdict, findings per severity) of a review's text."""
    # Totals and the verdict are read without emphasis and code marks; a label may need them: "**High** text" ends there.
    lines = text.splitlines()
    plain = [re.sub(r"[*`]+|__", "", re.sub(r"^(\s*)\*(?=\s)", r"\1-", line)) for line in lines]  # a "*" bullet stays one
    counts, totals = {"p1": 0, "p2": 0, "p3": 0}, {}
    for line, bare in zip(lines, plain):
        if TOTALS.fullmatch(bare):
            for word, n in re.findall(TOTAL, bare, re.I):
                level = LEVELS[word.lower()]
                totals[level] = max(totals.get(level, 0), int(n) if n.isdigit() else 0)
            continue
        m = LABEL.search(line) or LABEL.search(bare)  # bare: marks inside the brackets, "[**P1**]"
        if m and not NONE.fullmatch(m.string[m.end():]):
            counts[LEVELS[(m[1] or m[2] or m[3]).lower()]] += 1
    counts = {k: max(n, totals.get(k, 0)) for k, n in counts.items()}  # totals repeat the findings listed
    plain = "\n".join(plain)
    said = set(LABELLED.findall(plain) or BARE.findall(plain))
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
    """One reviews.jsonl line; `text` is None for an inconclusive run. A failed write never costs the review.

    No link is followed and no pipe waited on; the lock and the single write keep parallel runs' lines whole."""
    verdict, counts = judge(text or "")
    row = {"timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "round": n, "name": name, **tree,
           "exit_code": rc, "status": "inconclusive" if text is None else "ok", "verdict": verdict, "counts": counts,
           "result": str(result)}
    try:
        line = (json.dumps(row, ensure_ascii=False) + "\n").encode()
        fd = os.open(out / "reviews.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("not a regular file")
            fcntl.flock(fd, fcntl.LOCK_EX)
            if (n_written := os.write(fd, line)) != len(line):
                raise OSError(f"only {n_written} of {len(line)} bytes written")
        finally:
            os.close(fd)  # releases the lock
    except (OSError, ValueError) as e:  # ValueError: text that is not valid Unicode
        print(f"reviews.jsonl not written: {e}", file=sys.stderr)


def main(out_dir: str, name: str, prompt: str) -> int:
    if not out_dir or not os.path.isdir(out_dir):  # realpath("") is the cwd: an unset $OUT would write there
        print(f"INCONCLUSIVE: out-dir {out_dir!r} is not a folder")
        return 1
    out = Path(os.path.realpath(out_dir))
    # Before the run: a commit made meanwhile was not reviewed. Before the log: this run's own file is not a change.
    status = git("status", "--porcelain", "--untracked-files=normal")  # said outright: a git config can hide them
    tree = {"head": git("rev-parse", "HEAD"), "dirty": None if status is None else bool(status)}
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
        except OSError as e:  # missing, or not executable
            log_run(out, n, name, tree, None, None, result)
            why = "not found on PATH" if isinstance(e, FileNotFoundError) else f"did not start ({e.strerror})"
            print(f"INCONCLUSIVE: codex {why}; log {log.name}")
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
