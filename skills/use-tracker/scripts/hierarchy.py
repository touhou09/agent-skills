"""Markdown planning. The orchestrator supplies meaning, this module validates and applies one approved subset."""
import graphlib
import hashlib
import re
import unicodedata

LEVELS = ("epic", "story", "task", "subtask")
TYPES = ("Feature", "Bug", "Improvement", "Spike")
STEPS = "## 🧩 하위 작업"
BOX = re.compile(r"^- \[([xX ])\] (.+)$", re.M)
KEY = re.compile(r"[a-z][a-z0-9_-]{0,79}")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def comments_heading(body):
    """Find the first tracker heading outside fenced Markdown examples."""
    fence, indent = None, 0
    pattern = r"^## Comments[ \t]*\r?$|^( *)((?:[-+*]|\d{1,9}[.)]) +)?(`{3,}|~{3,})(.*)$"
    for line in re.finditer(pattern, body, re.M):
        spaces, item, marker, rest = line.groups()
        # A top-level heading or fence can also end the enclosing list item.
        if indent and len(spaces or "") < indent:
            fence, indent = None, 0
        if fence:
            if not item and marker and len(spaces) <= indent + 3 and marker.startswith(fence) and not rest.strip():
                fence, indent = None, 0
        elif not marker:
            return line
        elif len(spaces) <= 3 and (marker[0] == "~" or "`" not in rest):
            fence = marker
            indent = len(spaces + item) if item else 0
    return None


def step_span(body):
    """Only the managed checklist, never acceptance criteria or comments."""
    end = comments_heading(body)
    description = body[:end.start()] if end else body
    start = re.search("^" + STEPS + "$", description, re.M)
    if not start:
        return None
    stop = re.search(r"^##? ", description[start.end():], re.M)
    return start.end(), start.end() + stop.start() if stop else len(description)


def checklist(body):
    span = step_span(body)
    return [{"text": text, "done": mark != " "} for mark, text in BOX.findall(body[slice(*span)])] if span else []


def checked(body, text):
    span = step_span(body)
    matches = [m for m in BOX.finditer(body, *span) if m[2] == text] if span else []
    require(len(matches) == 1, "expected one matching checklist step")
    pos = matches[0].start(1)
    return body[:pos] + "x" + body[pos + 1:] if body[pos] == " " else body


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def line(value):
    return isinstance(value, str) and value.strip() == value and bool(value) and len(value.splitlines()) == 1


def lines(items):
    return isinstance(items, list) and all(line(x) for x in items) and len(set(map(normalized, items))) == len(items)


def boxes(steps):
    return STEPS + "\n" + "\n".join("- [ ] " + s for s in steps) + "\n\n"


def template(n):
    level = n["level"]
    goal, verify = {"epic": ("🎯 배경 & 목표", "✅ 완료 조건"), "story": ("👤 사용자 결과", "✅ 완료 조건"),
                    "task": ("🛠 변경 범위", "✅ 인수 조건"), "subtask": ("🎯 할 일", "✅ 확인 방법")}[level]
    container = level in ("epic", "story")
    checks = "\n".join("- [ ] " + (f"{i}. " if container else "") + s for i, s in enumerate(n["verify"], 1))
    body = f'## {goal}\n{n["goal"]}\n\n## {verify}\n{checks}\n\n## 🚫 범위 밖\n{n["outside"]}\n\n'
    if container:
        return body + "## ⏸️ 보류\n"
    return body + (boxes(n["steps"]) if n.get("steps") else "")


def validate(nodes):
    require(isinstance(nodes, list) and nodes, "expected a nonempty array")
    keys = {}
    for n in nodes:
        require(isinstance(n, dict), "expected a node")
        key = n.get("key")
        require(isinstance(key, str) and KEY.fullmatch(key) and key != "all" and key not in keys,
                f"invalid or duplicate key {key!r}")
        keys[key] = n
        level = n.get("level")
        require(level in LEVELS, f"{key}: invalid level")
        fields = {"key", "level", "parent", "steps"}
        if "id" in n:
            fields.add("id")
            require(line(n["id"]), f"{key}: invalid id")
        else:
            fields.update(("title", "type", "goal", "outside", "verify", "depends_on"))
            require(n.get("type") in TYPES and all(line(n.get(k)) for k in ("title", "goal", "outside"))
                    and n.get("verify") and lines(n["verify"]), f"{key}: need type, title, goal, outside and verify")
            require(all(re.fullmatch(r".+ — 확인: .+", text) for text in n["verify"]),
                    f"{key}: each check needs an outcome and method (결과 — 확인: 방법)")
            require(level != "task" or n.get("steps"), f"{key}: missing steps")
        require(not set(n) - fields, f"{key}: unexpected fields {sorted(set(n) - fields)}")
        require("parent" not in n or line(n["parent"]), f"{key}: invalid parent")
        require(lines(n.get("depends_on", [])), f"{key}: invalid dependencies")
        require("steps" not in n or (level == "task" and n["steps"] and lines(n["steps"])),
                f"{key}: invalid steps")
    return keys


def check_completion(graph, roots):
    """A container waits for its children, even though it has to be written first."""
    children = {}
    for issue, row in graph.items():
        children.setdefault(row["parent"], []).append(issue)
    edges, todo = {}, list(roots)
    while todo:
        issue = todo.pop()
        if issue in edges:
            continue
        require(issue in graph, f"missing dependency {issue}")
        edges[issue] = children.get(issue, []) + graph[issue]["depends_on"]
        todo.extend(edges[issue])
    graphlib.TopologicalSorter(edges).prepare()


def plan(adapter, project, nodes, apply, approved=None):
    """Run under the same root lock as create and update when writing. Validate everything before publishing."""
    keys = validate(nodes)
    selected = set(keys) if apply == ["all"] else set(apply)
    require(selected <= keys.keys(), "unknown selection")
    existing = adapter.inventory(project)
    by_key, titles = {}, {}
    for issue, row in existing.items():
        if row.get("plan_key"):
            by_key.setdefault(row["plan_key"], []).append(issue)
        titles.setdefault((row["parent"], normalized(str(row["title"] or ""))), []).append(issue)

    # Alias planned names to existing IDs before checking edges, including cycles through legacy links.
    refs = {}
    for key, n in keys.items():
        matches = by_key.get(key, [])
        require(len(matches) <= 1, f"{key}: multiple matches {matches}")
        if "id" in n:
            require(n["id"] in existing and (not matches or matches == [n["id"]]), f"{key}: missing or conflicting id")
        refs[key] = n.get("id") or (matches[0] if matches else key)
    require(len(set(refs.values())) == len(keys), "two nodes name the same ticket")
    rows = {}
    for key, n in keys.items():
        issue = refs[key]
        old = existing.get(issue)
        parent = n.get("parent", old and old["parent"])
        parent = refs.get(parent, parent)
        deps = [refs.get(d, d) for d in n["depends_on"]] if "depends_on" in n else []
        steps = n.get("steps", [])
        row = dict(key=key, project=project, level=n["level"], parent=parent, depends_on=deps,
                   action="create", state="backlog", selected=False)
        if "id" not in n:
            body = template(n)
            digest = hashlib.sha256(body.encode()).hexdigest()
        if old:
            require(old["plan_key"] in (None, key), f"{issue}: different plan key")
            require(old["parent"] == parent, f"{issue}: cannot reparent")
            require(old["level"] in (None, n["level"]), f"{issue}: level conflict")
            if "id" not in n:
                require(old["title"] == n["title"] and old["level"] == n["level"] and
                        old["depends_on"] == deps and n["type"] in old["labels"] and old["plan_digest"] == digest, f"{key}: plan key conflict")
            before = [s["text"] for s in old["steps"]]
            if steps and (before or "id" not in n):
                require(steps == before, f"{issue}: checklist conflict, review the current ticket")
            add = steps if not before else []
            change = "id" in n and (not old["level"] or add)
            row.update(id=issue, revision=old["revision"], title=old["title"], state=old["state"],
                       url=old["url"], labels=old["labels"],
                       depends_on=old["depends_on"], action="annotate" if change else "reuse", add_steps=add)
        else:
            match = (parent, normalized(n["title"]))
            require(match not in titles, f"{key}: review existing match {titles.get(match)} and use its id")
            titles[match] = [key]
            row.update(title=n["title"], labels=[n["type"]], body=body, plan_digest=digest)
        rows[issue] = row

    graph = {**existing, **rows}
    parents = {r["parent"] for r in graph.values()}
    for issue, row in rows.items():
        if row["action"] == "create" and row["level"] in ("epic", "story"):
            require(issue in parents, f"{issue}: empty container")
        parent = row["parent"]
        if parent and not row.get("id"):
            require(parent in graph and row["level"] != "epic" and
                    graph[parent]["level"] == LEVELS[LEVELS.index(row["level"]) - 1],
                    f"{issue}: missing parent or wrong level {parent}")
        require(len(set(row["depends_on"])) == len(row["depends_on"]), f"{issue}: duplicate dependency")
    edges = {}
    todo = list(reversed(rows))
    while todo:
        issue = todo.pop()
        if issue in edges:
            continue
        require(issue in graph, f"missing parent or dependency {issue}")
        row = graph[issue]
        edges[issue] = ([row["parent"]] if row["parent"] else []) + row["depends_on"]
        todo.extend(edges[issue])
    order = list(graphlib.TopologicalSorter(edges).static_order())
    check_completion(graph, edges)
    for issue, row in rows.items():
        ancestor = row["parent"]
        while ancestor:
            ancestor = graph[ancestor]["parent"]
            if ancestor and row["action"] == "create":
                # A new Story must not hide a previously direct Task from duplicate detection.
                matches = titles.get((ancestor, normalized(row["title"])), [])
                require(not matches, f"{issue}: review existing match {matches} and use its id")
    for issue, row in rows.items():
        if row["key"] in selected:
            for ref in edges[issue]:
                require(ref in existing or rows[ref]["key"] in selected, f"{issue}: select prerequisite {ref}")
            if row["parent"] in rows and not row.get("id"):
                p = rows[row["parent"]]
                require(p["action"] != "annotate" or p["key"] in selected or existing[row["parent"]]["level"],
                        f"{issue}: select parent level first")

    if approved is not None:
        require(approved == list(rows.values()), "preview changed, review the current plan before applying")
    ids = {}
    for issue in order:
        if issue not in rows:
            continue
        row = rows[issue]
        row["parent"] = ids.get(row["parent"], row["parent"])
        row["depends_on"] = [ids.get(d, d) for d in row["depends_on"]]
        row["selected"] = row["key"] in selected
        if row["selected"] and row["action"] != "reuse":
            saved = adapter.publish(project, row)
            ids[issue] = saved["id"]
            row.update(id=saved["id"], url=saved["url"])
    return list(rows.values())


def summarize(tickets):
    """Use the stage bar's non-canceled leaves. Never infer closure or authorize a dispatch."""
    by_id = {r["id"]: r for r in tickets}
    children = {}
    for row in tickets:
        children.setdefault(row["parent"], []).append(row["id"])
    for row in tickets:
        issue = row["id"]
        kids = children.get(issue, [])
        row["children"] = kids
        pending = list(kids)
        seen, leaves = {issue}, []
        while pending:
            child = pending.pop()
            if child in seen:
                continue
            seen.add(child)
            if child in children:
                pending.extend(children[child])
            elif by_id[child]["state"] != "canceled":
                leaves.append(by_id[child])
        row["progress"] = {"done": sum(t["state"] == "completed" for t in leaves), "total": len(leaves)}
        ready = (not kids and row["level"] in ("task", "subtask", None)
                 and row["state"] in ("backlog", "todo"))
        current, ancestors = row, set()
        while ready:
            ancestors.add(current["id"])
            if any(by_id.get(d, {}).get("state") != "completed" for d in current["depends_on"]):
                ready = False
                break
            parent = current["parent"]
            if not parent:
                break
            current = by_id.get(parent)
            if not current or parent in ancestors or current["state"] in ("completed", "canceled"):
                ready = False
        row["ready"] = ready
    return by_id
