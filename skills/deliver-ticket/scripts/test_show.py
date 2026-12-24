"""Tests for show.py on files in a temp dir. Run: python3 test_show.py"""
import os
import pathlib, subprocess, sys, tempfile

SHOW = pathlib.Path(__file__).resolve().parent / "show.py"
tmp = pathlib.Path(tempfile.mkdtemp())
(tmp / "a.py").write_text("import x\n\nclass Box:\n    size = 1\n\n    @staticmethod\n    def open(n):\n        return n\n\n\ndef other():\n    return Box.open(2)\n")
(tmp / "b.ts").write_text("const a = 1;\nexport function load(id: string) {\n  if (id) {\n    return id;\n  }\n}\nconst b = load('x');\n")
(tmp / "c.js").write_text("const x = load();\nfunction load() {\n  return 1;\n}\n")
(tmp / "long.txt").write_text("".join(f"line {i}\n" for i in range(1, 501)))


def show(*refs):
    return subprocess.run([sys.executable, str(SHOW), *refs], cwd=tmp, capture_output=True, text=True, check=True).stdout


out = show("a.py::Box.open")
assert out.startswith("### a.py:6-8\n"), out  # decorator line included
assert "6\t    @staticmethod" in out and "8\t        return n" in out, out

out = show("b.ts::load")
assert out.startswith("### b.ts:2-6\n"), out  # brace span
assert "6\t}" in out and "const b" not in out, out

out = show("c.js::load")
assert out.startswith("### c.js:2-4\n"), out  # the declaration, not an earlier call after a keyword

out = show("a.py:1-2")
assert out == "### a.py:1-2\n1\timport x\n2\t\n", repr(out)

assert show("nope.py::x") == "### nope.py::x: no such place\n"
assert show("a.py::missing") == "### a.py::missing: symbol not found\n"

out = show("long.txt::line 7")  # not a definition: lines around the first use
assert out.startswith("### long.txt:3-18\n") and "7\tline 7" in out, out

out = show("long.txt:1-200")  # PER cap
assert out.startswith("### long.txt:1-200 (shown to 150)\n") and out.count("\n") == 151, out

(tmp / "wide.txt").write_text(("한" * 200 + "\n") * 500)  # over the size the Bash tool saves to a file instead of printing
out = show("wide.txt:1-150", "wide.txt:201-350", "a.py:1-2")
assert len(out) < 30000 and "### wide.txt:201-350: skipped, " in out and "1\timport x" in out, out[-300:]

# A range or a line inside a Python function opens the whole function; the same lines are printed once.
assert show("a.py:7-7").startswith("### a.py:6-8\n") and show("a.py:12").startswith("### a.py:11-12\n")
out = show("a.py:7", "a.py::Box.open", "a.py:8-8")
assert out.count("return n") == 1 and out.count("already shown") == 2, out
assert show("long.txt:100").startswith("### long.txt:85-115\n")
(tmp / "big.py").write_text("def big():\n" + "    x = 1\n" * 300)
assert show("big.py:100-110").startswith("### big.py:100-110\n")  # too long to open whole
(tmp / "broken.py").write_text("def f(:\n    pass\n")
assert show("broken.py:1-2").startswith("### broken.py:1-2\n")

# A bare name: its definitions, then the lines that use it, from the files git tracks.
subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
subprocess.run(["git", "add", "a.py", "b.ts", "c.js"], cwd=tmp, check=True)
out = show("load")
assert "### b.ts:2-6\n" in out and "### c.js:2-4\n" in out, out
assert "### uses of load:\nb.ts:7:const b = load('x');\nc.js:1:const x = load();\n" in out, out
assert show("nowhere") == "### nowhere: no such name in tracked files\n"

(tmp / "rec.py").write_text("def deep():\n" + "    x = 1\n" * 180 + "    deep()\n")  # calls itself below the PER cap
(tmp / "docs").mkdir()  # a folder named like the symbol
(tmp / "docs/d.py").write_text("def docs():\n    pass\n")
for i in range(300):
    (tmp / f"docs/many{i}.py").write_text("def many():\n" + "    y = 'long enough to fill the output'\n" * 40)
subprocess.run(["git", "add", "."], cwd=tmp, check=True)
assert "rec.py:182:    deep()" in show("deep"), show("deep")[-300:]
assert "### docs/d.py:1-2\n" in show("docs")
out = show("many", "wide.txt:1-150", "load")  # headers and notices count too
assert len(out) < 30000 and " more definitions of many: docs/many" in out, (len(out), out[-600:])

(tmp / "docs/한:글.py").write_text("def hangul():\n    pass\n")  # git quotes such a path unless -z
subprocess.run(["git", "add", "."], cwd=tmp, check=True)
assert "### docs/한:글.py:1-2\n" in show("hangul")
out = show("wide.txt:1-150", "wide.txt:151-300", *[f"missing/{'x' * 60}{i}.py:1" for i in range(400)])
assert len(out) < 30000 and "places not shown, the output is full" in out, (len(out), out[-300:])
r = subprocess.run([sys.executable, str(SHOW), "load"], cwd=tmp, capture_output=True, text=True,
                   env={**os.environ, "GIT_DIR": str(tmp / "nowhere")})
assert r.returncode and "search failed" in r.stdout and "no such name" not in r.stdout, r  # not "no uses"

(tmp / "imp.py").write_text("from rec import deep\n")  # an import is a use; Python 3.9 gives it no line number
subprocess.run(["git", "add", "."], cwd=tmp, check=True)
subprocess.run(["git", "config", "grep.column", "true"], cwd=tmp, check=True)
assert "imp.py:1:from rec import deep" in show("deep").splitlines(), show("deep")[-300:]


# --log <exit code> <file>: the code, and the part of the log that says why; the code is passed on.
def log(code, text=None):
    f = tmp / "run.log"
    f.unlink(missing_ok=True)
    if text is not None:
        f.write_text(text)
    r = subprocess.run([sys.executable, str(SHOW), "--log", code, str(f)], capture_output=True, text=True)
    return r.returncode, r.stdout


noise = "".join(f"ok {i}\n" for i in range(500))
code, out = log("0", noise + "Ran 500 tests\n")
assert code == 0 and "exit 0" in out and "Ran 500 tests" in out and "ok 400\n" not in out, out
code, out = log("3", "ok\nFAIL: test_a\nTraceback\nAssertionError: 1 != 2\n" + noise + "FAILED (failures=1)\n")
assert code == 3 and "exit 3" in out and "AssertionError: 1 != 2" in out and "FAILED (failures=1)" in out, out
assert "ok 250\n" not in out, out
code, out = log("1", "Error: " + "x" * 90000 + "\n" + "Error: y\n" * 5000)
assert code == 1 and len(out) < 12000, len(out)
code, out = log("1")  # an earlier command of the chain failed, so this one never ran
assert code == 1 and "not run" in out, out
assert log("0")[0] == 1  # a pass without a log is no evidence

print("test_show: ok")
