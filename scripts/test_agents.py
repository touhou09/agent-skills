"""Frontmatter rules for agents/*.md. Run: python3 scripts/test_agents.py"""
import pathlib, re

AGENTS = pathlib.Path(__file__).resolve().parent.parent / "agents"


def front(path):
    m = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    assert m, f"{path.name}: no frontmatter"
    return dict(line.split(":", 1) for line in m[1].splitlines() if ":" in line)


for p in sorted(AGENTS.glob("*.md")):
    f = front(p)
    assert f.get("name", "").strip() == p.stem and f.get("description", "").strip(), f"{p.name}: name/description"

for name, turns in {"implementer": "24", "reviewer": "20", "coordinator": None}.items():
    f = front(AGENTS / f"{name}.md")
    assert f.get("tools", "").strip(), f"{name}: no tools"
    assert "model" not in f, f"{name}: model is pinned; the session or user setting decides"
    if turns:
        assert f.get("maxTurns", "").strip() == turns, f"{name}: maxTurns"

print("test_agents: ok")
