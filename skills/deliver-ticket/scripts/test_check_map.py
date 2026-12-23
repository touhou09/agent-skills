"""Tests for check_map.py. Run: python3 test_check_map.py"""
import pathlib, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from check_map import LIMIT, check  # noqa: E402

repo = pathlib.Path(tempfile.mkdtemp())
(repo / "src").mkdir()
(repo / "src/app.py").write_text("def handle_order():\n    pass\n\n\nclass Box:\n    def open(self):\n        pass\n")
(repo / "src/Makefile").write_text("all:\n")
(repo / "src/use.js").write_text("run(); // see ghost\n")

assert check(repo, "Open `src/app.py::handle_order` and `src/app.py`.") == []
assert check(repo, "`src/gone.py::x`") == ["no file: src/gone.py"]
assert check(repo, "`src/app.py::handle`") == ["no symbol: src/app.py::handle"]  # whole word only
assert check(repo, "`README.md` and `app.py::nothing`") == []  # bare file names are skipped
assert check(repo, "`src/app.py::Box.open`") == []  # class.method, as show.py opens it
assert check(repo, "`src/app.py::Box.shut`") == ["no symbol: src/app.py::Box.shut"]
assert check(repo, "`src/Makefile` and `src/`") == []  # a path needs a `/`, not an extension
assert check(repo, "`src/gone`") == ["no file: src/gone"]
assert check(repo, "`src/use.js::run` `src/use.js::ghost`") == [  # a call or a comment is not a definition
    "no symbol: src/use.js::run", "no symbol: src/use.js::ghost"]
assert check(repo, "x" * (LIMIT + 1)) == [f"too long: {LIMIT + 1} > {LIMIT} characters"]

print("test_check_map: ok")
