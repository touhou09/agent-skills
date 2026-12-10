"""Every pointer a skill's text gives to a file resolves: SKILL.md bodies send detail to references/*.md, so a
pointer that names a missing file hides the rule it stood for.

Run: python3 scripts/test_skill_refs.py
"""
import pathlib, re

ROOT = pathlib.Path(__file__).resolve().parents[1]
FENCE = re.compile(r"```.*?```", re.S)
LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)\s]*)?\)")
REF = re.compile(r"(?<![\w/.-])references/([\w.-]+\.md)\b")

known = {p.name for p in ROOT.glob("skills/*/references/*.md")}
bad = []
for doc in sorted(ROOT.glob("skills/*/SKILL.md")) + sorted(ROOT.glob("skills/*/references/*.md")):
    text = FENCE.sub("", doc.read_text())
    for target in LINK.findall(text):
        if re.match(r"[a-z]+:", target) or "/" not in target and "." not in target:
            continue  # a URL, or a placeholder such as (url)
        if not (doc.parent / target).exists():
            bad.append(f"{doc.relative_to(ROOT)}: link to {target}")
    if doc.name == "SKILL.md":
        for name in REF.findall(text):
            if not (doc.parent / "references" / name).exists() and name not in known:
                bad.append(f"{doc.relative_to(ROOT)}: references/{name} exists in no skill")

assert not bad, "\n".join(bad)
print("test_skill_refs: ok")
