"""Tests for check_map.py. Run: python3 test_check_map.py"""
import pathlib, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from check_map import LIMIT, check  # noqa: E402

repo = pathlib.Path(tempfile.mkdtemp())
(repo / "src").mkdir()
(repo / "src/app.py").write_text("def handle_order():\n    pass\n")

assert check(repo, "Open `src/app.py::handle_order` and `src/app.py`.") == []
assert check(repo, "`src/gone.py::x`") == ["no file: src/gone.py"]
assert check(repo, "`src/app.py::handle`") == ["no symbol: src/app.py::handle"]  # whole word only
assert check(repo, "`README.md` and `app.py::nothing`") == []  # bare file names are skipped
assert check(repo, "x" * (LIMIT + 1)) == [f"too long: {LIMIT + 1} > {LIMIT} characters"]

print("test_check_map: ok")
