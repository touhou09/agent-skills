"""Tests for review.py with a fake codex first on PATH. Run: python3 test_review.py"""
import os, pathlib, subprocess, sys, tempfile, threading

REVIEW = pathlib.Path(__file__).resolve().parent / "review.py"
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
assert code == 1 and out.startswith("INCONCLUSIVE") and "Traceback" not in out, out
for bad in ("", str(tmp / "missing")):  # unset $OUT or a missing folder: never fall back to the cwd
    code, out = review("x", out_dir=bad)
    assert code == 1 and out.startswith("INCONCLUSIVE") and "Traceback" not in out, out
assert not list((tmp / "cwd").iterdir()) and not (tmp / "missing").exists()
print("ok")
