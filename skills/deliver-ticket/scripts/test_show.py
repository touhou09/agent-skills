"""Tests for show.py on files in a temp dir. Run: python3 test_show.py"""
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
assert out.startswith("### long.txt:1-200 (shown to 90)\n") and out.count("\n") == 91, out

out = show(*[f"long.txt:{i * 100 + 1}-{i * 100 + 90}" for i in range(5)])  # TOTAL cap: 360 lines per call
assert "### long.txt:301-390\n" in out and "### long.txt:401-490: skipped, 360 lines per call already shown" in out, out
assert sum(1 for x in out.splitlines() if not x.startswith("###")) == 360, out

print("test_show: ok")
