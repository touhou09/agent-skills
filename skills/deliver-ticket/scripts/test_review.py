"""Tests for review.py with a fake codex first on PATH. Run: python3 test_review.py"""
import contextlib, io, json, os, pathlib, subprocess, sys, tempfile, threading

REVIEW = pathlib.Path(__file__).resolve().parent / "review.py"
sys.path.insert(0, str(REVIEW.parent))
import review as review_py  # noqa: E402
tmp = pathlib.Path(tempfile.mkdtemp())
(tmp / "bin").mkdir()
(tmp / "real").mkdir()
(tmp / "cwd").mkdir()
(tmp / "link").symlink_to(tmp / "real")
PROMPT = "- Review the diff.\n"  # passed as text; a leading "-" must not read as an option
fake = tmp / "bin" / "codex"
# Reads stdin first (hangs unless review.py closes it), refuses a -o path through a symlink like codex does.
fake.write_text(f"""#!{sys.executable}
import os, sys
sys.stdin.read()
args = sys.argv[1:]
out = args[args.index("-o") + 1]
assert args[:3] == ["exec", "-s", "read-only"] and args[-2:] == ["--", "- Review the diff.\\n"], args
if os.path.realpath(out) != out:
    sys.exit("Not a directory")
mode = os.environ["FAKE_MODE"]
print("codex log line")
if mode == "fail":
    sys.exit("boom")
if mode != "nowrite":
    open(out, "w").write("" if mode == "empty" else mode + " findings\\n")
""")
fake.chmod(0o755)


def review(mode, path=None, out_dir=None):
    env = {**os.environ, "PATH": path or f"{tmp / 'bin'}{os.pathsep}{os.environ['PATH']}", "FAKE_MODE": mode}
    p = subprocess.Popen([sys.executable, str(REVIEW), str(tmp / "link") if out_dir is None else out_dir, "rev", PROMPT],
                         cwd=tmp / "cwd", stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    timer = threading.Timer(30, p.kill)  # communicate() would close our stdin, so kill on a timer instead
    timer.start()
    out = p.stdout.read()
    timer.cancel()
    assert p.wait() != -9, "review.py hung: stdin not closed"
    return p.returncode, out


real = os.path.realpath(tmp / "real")
code, out = review("FIRST")
assert code == 0, out
assert out.startswith(f"result: {real}/rev-1.md\n") and "FIRST findings" in out, out

code, out = review("SECOND")  # fresh result path, never the first result
assert code == 0 and out.startswith(f"result: {real}/rev-2.md\n"), out
assert "SECOND findings" in out and "FIRST" not in out, out

code, out = review("empty")
assert code == 1 and out.startswith("INCONCLUSIVE") and "findings" not in out, out
assert "codex log line" in out, out  # log tail shown

code, out = review("fail")
assert code == 1 and out.startswith("INCONCLUSIVE") and "boom" in out and "findings" not in out, out
assert sorted(p.name for p in (tmp / "real").glob("rev-*.log")) == [f"rev-{n}.log" for n in range(1, 5)]

(tmp / "real" / "rev-5.md").write_text("STALE findings\n")  # kept result, its log removed
code, out = review("nowrite")  # codex exits 0 but writes nothing
assert code == 1 and out.startswith("INCONCLUSIVE") and "STALE" not in out, out

code, out = review("x", path=str(tmp / "nobin"))  # no codex on PATH
assert code == 1 and out == f"INCONCLUSIVE: codex not found on PATH; log {real}/rev-7.log\n", out
for bad in ("", str(tmp / "missing")):  # unset $OUT or a missing folder: never fall back to the cwd
    code, out = review("x", out_dir=bad)
    assert code == 1 and out.startswith("INCONCLUSIVE") and "Traceback" not in out, out
rows = [json.loads(line) for line in (tmp / "real" / "reviews.jsonl").read_text().splitlines()]
assert [r["round"] for r in rows] == [1, 2, 3, 4, 6, 7], rows  # one line a run; 5 was a kept result
assert [r["status"] for r in rows] == ["ok", "ok"] + ["inconclusive"] * 4, rows
assert [r["exit_code"] for r in rows] == [0, 0, 0, 1, 0, None], rows  # codex's own code; None: it never ran
for r in rows:
    assert list(r) == ["timestamp", "round", "name", "head", "dirty", "exit_code", "status", "verdict", "counts", "result"], r
    assert r["name"] == "rev" and r["head"] is None and r["dirty"] is None and r["verdict"] == "UNKNOWN" and r["counts"] == {"p1": 0, "p2": 0, "p3": 0}, r
    assert r["result"] == f"{real}/rev-{r['round']}.md" and r["timestamp"].endswith("Z"), r

# A review in a git checkout records its head; a log that cannot be written never costs the review.
git = ["git", "-C", str(tmp / "cwd"), "-c", "user.name=t", "-c", "user.email=t@example.test", "-c", "commit.gpgsign=false"]
subprocess.run(git + ["init", "-q"], check=True)
subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "x"], check=True)
head = subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
code, out = review("- [P1] a.py:3 wrong\n- [P2] b")
last = json.loads((tmp / "real" / "reviews.jsonl").read_text().splitlines()[-1])
assert code == 0 and last["head"] == head and last["verdict"] == "CHANGES_REQUESTED" and last["counts"] == {"p1": 1, "p2": 1, "p3": 0}, last
assert last["dirty"] is False, last
(tmp / "cwd" / "a").write_text("1")
subprocess.run(git + ["add", "a"], check=True)
review("PASS")
assert json.loads((tmp / "real" / "reviews.jsonl").read_text().splitlines()[-1])["dirty"] is True  # head alone is not what it read
subprocess.run(git + ["rm", "-q", "--cached", "a"], check=True)
review("PASS")  # a new file nobody added yet was read too
assert json.loads((tmp / "real" / "reviews.jsonl").read_text().splitlines()[-1])["dirty"] is True
(tmp / "cwd" / "a").unlink()
(tmp / "noexec").mkdir()
(tmp / "noexec" / "codex").write_text("x")  # on PATH, not executable
code, out = review("x", path=str(tmp / "noexec"))
last = json.loads((tmp / "real" / "reviews.jsonl").read_text().splitlines()[-1])
assert code == 1 and out.startswith("INCONCLUSIVE") and "Traceback" not in out, out
assert (last["exit_code"], last["status"]) == (None, "inconclusive"), last
(tmp / "blocked").mkdir()
(tmp / "blocked" / "reviews.jsonl").mkdir()
code, out = review("PASS", out_dir=str(tmp / "blocked"))
assert code == 0 and "result: " in out and "Traceback" not in out, out
# The log is never written through a link or into a pipe; either way the review and its exit code stay as they were.
(tmp / "blocked" / "reviews.jsonl").rmdir()
(tmp / "target").write_text("keep\n")
(tmp / "blocked" / "reviews.jsonl").symlink_to(tmp / "target")
code, out = review("PASS", out_dir=str(tmp / "blocked"))
assert code == 0 and "result: " in out and "PASS findings" in out and "not written" in out and "Traceback" not in out, out
assert (tmp / "target").read_text() == "keep\n"
(tmp / "blocked" / "reviews.jsonl").unlink()
os.mkfifo(tmp / "blocked" / "reviews.jsonl")
code, out = review("PASS", out_dir=str(tmp / "blocked"))  # no reader: a blocking open would hang here
assert code == 0 and "PASS findings" in out and "not written" in out, out
reader = os.open(tmp / "blocked" / "reviews.jsonl", os.O_RDONLY | os.O_NONBLOCK)  # with one, the open itself succeeds
code, out = review("fail", out_dir=str(tmp / "blocked"))
assert code == 1 and out.count("INCONCLUSIVE: codex exit 1") == 1 and "not a regular file" in out, out
assert os.read(reader, 100) == b"", "nothing may reach the pipe"
os.close(reader)
# A name that is not valid UTF-8 cannot be encoded; that costs the log line only.
with contextlib.redirect_stderr(io.StringIO()) as err:
    review_py.log_run(tmp / "real", 1, "\udcff", {}, 0, "PASS", "x")
assert "not written" in err.getvalue(), err.getvalue()
# Parallel runs append whole lines.
(tmp / "many").mkdir()
append = ("import pathlib, sys; sys.path.insert(0, sys.argv[1]); import review\n"
          "for n in range(25): review.log_run(pathlib.Path(sys.argv[2]), n, sys.argv[3] * 20000, {}, 0, 'PASS', 'x')")
procs = [subprocess.Popen([sys.executable, "-c", append, str(REVIEW.parent), str(tmp / "many"), c]) for c in "abcdef"]
assert [p.wait(60) for p in procs] == [0] * 6
many = [json.loads(line) for line in (tmp / "many" / "reviews.jsonl").read_text().splitlines()]
assert sorted((r["name"][0], r["round"]) for r in many) == [(c, n) for c in "abcdef" for n in range(25)]
assert all(r["name"] == r["name"][0] * 20000 for r in many)
subprocess.run(["rm", "-rf", str(tmp / "cwd" / ".git")], check=True)

# Severity: the label that opens a finding counts once; words in its prose do not.
for text, verdict, counts in (
        ("PASS", "PASS", (0, 0, 0)), ("**PASS**\n", "PASS", (0, 0, 0)), ("Verdict: PASS\nNo P1 or P2 findings.", "PASS", (0, 0, 0)),
        ("- [P0] a\n- [P1] b\n* **P1** c\n1. P1: d", "CHANGES_REQUESTED", (4, 0, 0)),
        ("- blocker: a\n- [must] b\n- **Critical** - c\n- High: d", "CHANGES_REQUESTED", (4, 0, 0)),
        ("- [P2] a\n- should: b\n- [medium] c", "CHANGES_REQUESTED", (0, 3, 0)),
        ("- [P3] a\n- nit: b\n- (low) c", "UNKNOWN", (0, 0, 3)),
        ("PASS\n- [P3] a", "PASS", (0, 0, 1)), ("PASS\n- [P1] a", "CHANGES_REQUESTED", (1, 0, 0)),
        ("- a.py:3 [P1] the P2 case should fail on high load", "CHANGES_REQUESTED", (1, 0, 0)),
        ("- IN, [must] `a.py::f` breaks", "CHANGES_REQUESTED", (1, 0, 0)),
        ("### P1\n\nText", "CHANGES_REQUESTED", (1, 0, 0)), ("Severity: high", "CHANGES_REQUESTED", (1, 0, 0)),
        ("CHANGES_REQUESTED", "CHANGES_REQUESTED", (0, 0, 0)), ("Verdict: CHANGES REQUESTED", "CHANGES_REQUESTED", (0, 0, 0)),
        ("You should pass the low value.\nHigh load must not fail.", "UNKNOWN", (0, 0, 0)),
        ("The tests pass.", "UNKNOWN", (0, 0, 0)), ("Not PASS", "UNKNOWN", (0, 0, 0)), ("", "UNKNOWN", (0, 0, 0)),
        ("- PASS: unit tests\n- [P2] a", "CHANGES_REQUESTED", (0, 1, 0)), ("PASS: unit tests\n- [P2] a", "CHANGES_REQUESTED", (0, 1, 0)),
        ("- PASS\n- [P2] a", "CHANGES_REQUESTED", (0, 1, 0)), ("PASS. Nothing blocks.\n- [P2] a", "PASS", (0, 1, 0)),
        ("**Verdict: PASS**\n- [P2] a", "PASS", (0, 1, 0)),
        ("**PASS**: unit tests\n[P2] bug", "CHANGES_REQUESTED", (0, 1, 0)), ("  PASS: unit tests\n[P2] bug", "CHANGES_REQUESTED", (0, 1, 0)),
        ("- **High** Authentication bypass", "CHANGES_REQUESTED", (1, 0, 0)),  # the emphasis is what closes the label
        ("- **Critical** Missing authorization\nPASS", "CHANGES_REQUESTED", (1, 0, 0)),
        ("- **Should** Fix error handling", "CHANGES_REQUESTED", (0, 1, 0)),
        ("- __Critical__ a\n- `High` b\n- *must* c\n- _blocker_ d\n- __P1__ e\n- **[P1]** f\nHigh: g", "CHANGES_REQUESTED", (7, 0, 0)),
        ("- [**P1**] bug\nPASS", "CHANGES_REQUESTED", (1, 0, 0)), ("- [`P2`] bug", "CHANGES_REQUESTED", (0, 1, 0)),
        ("- [**P1**] none\n- [`P2`]: 0 findings\nPASS", "PASS", (0, 0, 0)),
        ("**Severity:** High\n__Severity__: __medium__", "CHANGES_REQUESTED", (1, 1, 0)),
        ("high_load must not fail\n__P1__: 0, __P2__: none\nPASS", "PASS", (0, 0, 0)),
        ("PASS\n- **High** a\n**", "CHANGES_REQUESTED", (1, 0, 0)),  # a line of marks only
        ("* **PASS**\n[P2] bug", "CHANGES_REQUESTED", (0, 1, 0)), ("`PASS`: lint\n__PASS__: tests\n[P2] bug", "CHANGES_REQUESTED", (0, 1, 0)),
        ("PASS\nP1: 0, P2: 0", "PASS", (0, 0, 0)), ("**PASS**\n**P1**: 0 | **P2**: none | **P3**: 0 findings", "PASS", (0, 0, 0)),
        ("PASS\nP1: 0, P2: 1\n- [P2] a", "PASS", (0, 1, 0)), ("P1: 0, P2: 2", "CHANGES_REQUESTED", (0, 2, 0)),
        ("Verdict: PASS\nCHANGES_REQUESTED: the earlier round, now fixed", "PASS", (0, 0, 0)),
        ("PASS\n## Final verdict\n\n**CHANGES_REQUESTED**", "CHANGES_REQUESTED", (0, 0, 0)),
        ("**Overall verdict:** PASS\n[P1] a", "CHANGES_REQUESTED", (1, 0, 0)),
        ("P1: 0\nP2: none\nP3 - 0 findings\nPASS", "PASS", (0, 0, 0))):
    assert review_py.judge(text) == (verdict, dict(zip(("p1", "p2", "p3"), counts))), (text, review_py.judge(text))
assert not list((tmp / "cwd").iterdir()) and not (tmp / "missing").exists()
print("ok")
