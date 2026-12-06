"""Orca 1.4.271 answers orchestration reads with a concise view; --full gives the record the scripts read.

A fake `orca` on PATH answers like 1.4.271: the concise view without --full, the full record with it. The shapes
are Orca's as captured from 1.4.271; every value is made up. Run: python3 test_orca_views.py"""
import contextlib, importlib.util, io, json, os, pathlib, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path[:0] = [str(HERE), str(REPO / "skills" / "reap-resources" / "scripts"), str(REPO / "skills" / "setup-pc" / "scripts")]

RUN, CARD = "run_test1", "repo-1::/tmp/cards/acme-eng-12"


def worker(dispatch, task, term, outcome, parent=None, wt=CARD):
    """One row of `worker-list --full`."""
    return {"dispatchId": dispatch, "taskId": task, "runId": RUN, "workerState": outcome, "dispatchStatus": "dispatched",
            "agentTerminalHandle": term, "terminalState": "active", "coordinatedFrom": None,
            "resource": {"id": f"wtr_{dispatch}", "ownershipState": "owned", "releaseState": "none", "retainedReason": None,
                         "terminalHandle": term, "worktreeId": wt, "endpointId": "ep-1", "endpointIncarnation": "ep-1",
                         "originDispatchId": dispatch, "ownerDispatchId": dispatch, "releaseRequestedAt": None,
                         "releaseCompletedAt": None, "releaseError": None, "recoveryAttemptCount": 0,
                         "lastRecoveryAt": None, "autoReleaseAt": None, "archive": {"source": None, "status": None}},
            "projection": {"id": dispatch, "dispatchId": dispatch, "taskId": task, "runId": RUN, "role": "worker",
                           "parent": {"taskId": parent} if parent else None,
                           "provider": {"id": "claude", "model": "claude-test"}, "host": {"kind": "local", "id": "local"},
                           "workspace": {"id": wt, "kind": "folder_or_worktree"},
                           "stage": {"worker": outcome, "dispatch": "dispatched", "detail": "working", "activity": "working"},
                           "outcome": outcome, "liveness": {"verdict": "live", "observedAt": 1764900000000, "source": "pty"},
                           "evidence": {"durable": True, "liveStatus": "live", "lastObservedAt": 1764900000000},
                           "resource": {"state": "owned"}, "nextAction": {"kind": "none", "argv": []},
                           "attention": {"categories": [], "requiresAction": False}}}


def concise_worker(w):
    """The same row as `worker-list` prints it without --full."""
    return {"dispatchId": w["dispatchId"], "taskId": w["taskId"], "state": "ready", "outcome": w["projection"]["outcome"],
            "liveness": "live", "agent": "claude/claude-test", "terminal": w["agentTerminalHandle"],
            "terminalState": w["terminalState"], "workspace": w["resource"]["worktreeId"], "host": "local"}


def task(tid, title, spec, dispatch):
    return {"id": tid, "run_id": RUN, "parent_id": None, "created_by_terminal_handle": None, "created_by_pane_key": None,
            "created_by_process_incarnation": None, "created_by_run_generation": 1, "task_title": title,
            "display_name": title, "spec": spec, "status": "dispatched", "deps": "[]", "result": None,
            "created_at": "2026-12-04 10:00:00", "completed_at": None, "assignee_handle": None, "dispatch_id": dispatch}


WORKERS = [worker("ctx_b2", "task_b2", "term_b2", "in_progress", parent="task_lead"),
           worker("ctx_c3", "task_c3", "term_c3", "succeeded", wt="repo-1::/tmp/cards/other"),
           worker("ctx_a1", "task_lead", "term_lead", "in_progress", wt="repo-1::/tmp/cards/lead")]
TASKS = [task("task_b2", "ACME-ENG-12 fix the thing", "ACME-ENG-12: fix the thing\nmore", "ctx_b2"),
         task("task_c3", "XYZ-7 other lead's unit", "XYZ-7: other", "ctx_c3"),
         task("task_lead", "lead", "lead of the program", "ctx_a1")]
RUN_REC = {"id": RUN, "objective": "test program", "coordinator_handle": "term_lead", "consumer_generation": 1,
           "legacy": 0, "created_at": "2026-12-04 09:00:00", "updated_at": "2026-12-04 09:00:00"}
REMOVED = {"coverage": "complete", "recordedSince": "2026-12-01", "tasks": 0, "dispatches": 0, "workers": 0,
           "terminals": 0, "activeWorkersAtRemoval": 0, "lastRemovedAt": None}
MAIL = {"id": "msg_1", "type": "worker_done", "from_handle": "term_b2", "to_handle": f"run:{RUN}", "subject": "done",
        "body": "did it", "payload": json.dumps({"dispatchId": "ctx_b2"}), "thread_id": None, "run_id": RUN,
        "created_at": "2026-12-04 11:00:00", "read": 0, "priority": "normal", "sequence": 1}
CONCISE_MAIL = {"id": "msg_1", "type": "worker_done", "from": "term_b2", "to": f"run:{RUN}", "subject": "done",
                "handled": False, "body": "did it"}
VIEWS = {  # verb: (concise, full)
    "worker-list": ({"workers": [concise_worker(w) for w in WORKERS], "scope": {"run": RUN, "source": "flag"}},
                    {"workers": WORKERS, "counts": {"active": 3, "retained": 0, "released": 0},
                     "page": {"limit": 100, "total": 3, "hasMore": False, "nextCursor": None},
                     "scope": {"run": RUN, "source": "flag"}}),
    "task-list": ({"runId": RUN, "tasks": [{"id": t["id"], "status": t["status"], "title": t["task_title"]} for t in TASKS]},
                  {"runId": RUN, "legacyReadOnly": False, "tasks": TASKS, "count": len(TASKS)}),
    "run-current": ({"runId": RUN}, {"run": RUN_REC}),
    "run-show": ({"runId": RUN, "objective": RUN_REC["objective"], "removedWork": REMOVED}, {"run": RUN_REC, "removedWork": REMOVED}),
    "check": ({"messages": [CONCISE_MAIL]},
              {"runId": RUN, "dispatchId": None, "deliveryId": "dlv_1", "messages": [MAIL], "count": 1, "acknowledged": None}),
    "inbox": ({"messages": [CONCISE_MAIL]}, {"messages": [MAIL], "count": 1}),
    "gate-list": ({"runId": RUN, "gates": []}, {"runId": RUN, "gates": [], "count": 0}),
    "send": ({"messageId": "msg_2"}, {"messageId": "msg_2"}),
}
WORKTREES = {"worktrees": [{"id": CARD, "path": "/tmp/cards/acme-eng-12", "isMainWorktree": False, "branch": "acme-eng-12"}],
             "hostScope": "local", "totalCount": 1, "truncated": False}
FAKE = """
import json, os, sys
a = sys.argv[1:]
with open(os.environ["FAKE_ORCA_LOG"], "a") as f:
    f.write(json.dumps(a) + "\\n")
views, wts = json.load(open(os.environ["FAKE_ORCA_FIX"]))
if a[:2] == ["worktree", "list"]:
    out = wts
elif a[:1] == ["orchestration"] and a[1] in views:
    out = views[a[1]][1 if "--full" in a else 0]
else:
    out = None
print(json.dumps({"ok": True, "result": out} if out is not None else {"ok": False, "error": {"code": "unexpected"}}))
"""

tmp = pathlib.Path(tempfile.mkdtemp())
LOG = tmp / "calls.jsonl"
(tmp / "fix.json").write_text(json.dumps([VIEWS, WORKTREES]))
(tmp / "orca").write_text(f"#!{sys.executable}" + FAKE)
(tmp / "orca").chmod(0o755)
os.environ.update(PATH=f"{tmp}{os.pathsep}{os.environ['PATH']}", SKILLS_SYNC_ORCA=str(tmp / "orca"),
                  ORCA_TERMINAL_HANDLE="term_lead", FAKE_ORCA_LOG=str(LOG), FAKE_ORCA_FIX=str(tmp / "fix.json"),
                  ORCH_FLEET_STATE=str(tmp / "fleet"), PROGRAMS_HOME=str(tmp / "programs"), AGENT_SKILLS_STATE=str(tmp / "state"),
                  ORCH_FLEET_CONFIG=str(tmp / "none.json"), AGENT_SKILLS_CONFIG=str(tmp / "none.json"),
                  ORCH_BRIEF_LAST=str(tmp / "brief-last"), TZ="UTC")

import prog, dash, fleet, patrol, orca_settings, reap, setup_check  # noqa: E402

# Lead scope (projection.parent.taskId) and the in-flight count (projection.outcome): the lead ctx_a1 owns ctx_b2.
prog.LEAD["dispatch"] = "ctx_a1"
units = prog.run_workers(RUN)
assert [w["dispatchId"] for w in units] == ["ctx_b2"], units
assert [w["dispatchId"] for w in units if (w.get("projection") or {}).get("outcome") == "in_progress"] == ["ctx_b2"]
# Terminal (agentTerminalHandle).
assert prog.own_worker(prog.all_workers(RUN), "term_lead")["dispatchId"] == "ctx_a1"

# Ticket mapping from the task spec, a hyphenated team key whole; tasks scoped to the lead's units.
tasks = prog.run_tasks(RUN)
assert [t["id"] for t in tasks] == ["task_b2"], tasks
assert prog.dispatch_tickets(units, tasks) == {"ctx_b2": "ACME-ENG-12"}
# A Dispatch with no spawned line in the ledger gets one from its task's created_at.
spawns = prog.with_orca_spawns([], units, tasks)
assert [(e["ticket"], e["note"]) for e in spawns] == [("ACME-ENG-12", "ctx_b2")], spawns

# LANDED-BUT-OPEN finds the card by resource.worktreeId.
landed = [{"ts": "2026-12-04T12:00:00+00:00", "ev": "landed", "pr": 5, "ticket": "ACME-ENG-12", "sha": "a"}]
left = prog.landed_but_open(landed, units, tasks, WORKTREES["worktrees"])
assert [(t, d) for t, d, *_ in left] == [("ACME-ENG-12", "ctx_b2")], left

# The ticket key keeps its hyphenated team prefix; a sub-unit suffix, a date and a lowercase branch stay as they were.
assert prog.TICKET_ID.search("LIVE-ACME-226: x").group(0) == "LIVE-ACME-226"
assert prog.TICKET_ID.search("ABC-1-K2").group(0) == "ABC-1"
assert not prog.TICKET_ID.search("2026-09")
assert dash.TICKET_RE.search("LIVE-ACME-226 fix").group(1) == "LIVE-ACME-226"
assert dash.TICKET_RE.search("fix-abc-12").group(1) == "abc-12"
assert dash.TICKET_RE.search("ABC-1-K2").group(1) == "ABC-1"
assert not dash.TICKET_RE.search("2026-09")
# Hyphenated words with no number at the end take linear time, not exponential backtracking.
slow = time.monotonic()
assert not prog.TICKET_ID.search("ABCDEF-" * 40 + "END") and not dash.TICKET_RE.search("ABCDEF-" * 40 + "END")
assert time.monotonic() - slow < 1, time.monotonic() - slow

# run-current: the bound run's id (result.run.id); own_dispatch matches this terminal (agentTerminalHandle).
assert orca_settings.binding()["id"] == RUN
os.environ["ORCA_TERMINAL_HANDLE"] = "term_b2"
assert orca_settings.own_dispatch()["dispatchId"] == "ctx_b2"
os.environ["ORCA_TERMINAL_HANDLE"] = "term_lead"

# Dashboard: units, their ticket and worktree, the run's objective, tasks with their title.
o = dash.fetch_orca({"run": RUN, "lead_dispatch": "ctx_a1"})
assert o["run"].get("objective") == "test program", o["run"]
shaped = dash.shape_workers(o["workers"], [], o["tasks"])
row = shaped[0]
assert (row["dispatch"], row["ticket"], row["worktree"], row["outcome"], row["liveness"]) == \
    ("ctx_b2", "ACME-ENG-12", "acme-eng-12", "in_progress", "live"), row
assert [(t["id"], t["ticket"]) for t in dash.shape_tasks(o["tasks"], shaped)] == [("task_b2", "ACME-ENG-12")]

# Fleet: a run's workers and tasks; the dashboard answer goes to the Run run-current binds.
f = fleet.fetch_run({"id": RUN}, True)
assert f["workers"][0]["projection"]["outcome"] == "in_progress" and f["tasks"][0]["created_at"]
sends = []
fleet.mail_decision({"id": "d1", "answer": "yes"}, "term_lead", {},
                    lambda *a: sends.append(a) or fleet.orca(*a))
assert [a[a.index("--to") + 1] for a in sends if a[1] == "send"] == [f"run:{RUN}"], sends

# Mail: worker_done carries its payload (dispatchId), and inbox its sender and time.
_, msgs = prog.batch(prog.orca_json("orchestration", "check"))
assert prog.payload_of(msgs[0]).get("dispatchId") == "ctx_b2", msgs
assert fleet.orca_messages_sent(fleet.orca("orchestration", "inbox")["messages"])[0]["from"] == "term_b2"

# patrol and reap-resources read the same rows.
assert patrol.orca_all("orchestration", "worker-list")["workers"][0]["agentTerminalHandle"] == "term_b2"
rows = reap.orca_workers()
assert {(w.get("resource") or {}).get("worktreeId") for w in rows} >= {CARD}, rows

# setup-pc's check and setup.py see the bound Run.
assert any(RUN in str(r) for r in setup_check.check_orca({})), setup_check.check_orca({})
spec = importlib.util.spec_from_file_location("agent_skills_setup", REPO / "scripts" / "setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)
out = io.StringIO()
with contextlib.redirect_stdout(out):
    setup.orca_run()
assert f"already bound to {RUN}" in out.getvalue(), out.getvalue()

# A pending gate on a board lead's Run is the owner's to answer: the brief lists it under 지금 오너가 할 일 with its lead,
# how long it has waited and the task it unblocks. Once resolved it leaves the list on the next render.
import board  # noqa: E402

GATE = {"id": "gate_1", "run_id": RUN, "task_id": "task_b2", "status": "pending", "question": "Land PR #5: ACME-ENG-12?",
        "options": json.dumps(["land", "hold"]), "resolution": None, "created_at": "2026-12-04 05:00:00", "resolved_at": None}


def gates(*full):
    VIEWS["gate-list"] = ({"runId": RUN, "gates": [{"id": g["id"], "taskId": g["task_id"], "status": g["status"],
                                                    "question": g["question"]} for g in full]},
                          {"runId": RUN, "gates": list(full), "count": len(full)})
    (tmp / "fix.json").write_text(json.dumps([VIEWS, WORKTREES]))


gates(GATE)
# A lead the fleet derives (its session declares the role and coordinates its own Run) is on no board list: its Run's
# gates show all the same, named by its session, read once. A lead started with worker-start shares its dispatcher's
# Run (`run` is that Run, `coordinates` is unset) and can open no gate there: the Run's gates are not its own.
FLEET_LEAD = {"id": "repo-1::/tmp/cards/lead", "kind": "orchestration", "name": "lead one", "run": RUN, "coordinates": RUN,
              "phase": "working", "parent": None, "gh_repo": "acme/app", "terminals": [{"handle": "term_lead"}]}
SHARED_LEAD = {**FLEET_LEAD, "id": "repo-1::/tmp/cards/lead-two", "name": "lead two", "coordinates": None,
               "dispatch": "ctx_d4", "terminals": [{"handle": "term_lead_two"}]}
(tmp / "fleet").mkdir(parents=True, exist_ok=True)
(tmp / "fleet" / "state.json").write_text(json.dumps({"generated_at": "2026-12-04T12:00:00Z",
                                                      "sessions": [SHARED_LEAD, FLEET_LEAD]}))
calls = len(LOG.read_text().splitlines())
text = board.render(now=fleet.parse("2026-12-04T12:00:00Z"), fill=True)["text"]
assert "- 게이트: Land PR #5: ACME-ENG-12? · lead one · 7h 전부터 → ACME-ENG-12 fix the thing" in text.splitlines(), text
assert "lead two ·" not in text, text
assert sum(a[:2] == ["orchestration", "gate-list"] for a in map(json.loads, LOG.read_text().splitlines()[calls:])) == 1
# A board lead row linked to that session (`board set --worktree`) takes the fleet row's place, and its gates.
board.set_row("lead-x", kind="lead", repo="acme/app", worktree=FLEET_LEAD["id"])
text = board.render(now=fleet.parse("2026-12-04T12:00:00Z"), fill=True)["text"]
assert "- 게이트: Land PR #5: ACME-ENG-12? · lead-x · 7h 전부터 → ACME-ENG-12 fix the thing" in text.splitlines(), text
board.drop("lead-x")
(tmp / "fleet" / "state.json").unlink()
board.lead_add("lead-a", "term_lead", "acme/app", run=RUN)
text = board.render(now=fleet.parse("2026-12-04T12:00:00Z"))["text"]
assert "- 게이트: Land PR #5: ACME-ENG-12? · lead-a · 7h 전부터 → ACME-ENG-12 fix the thing" in text.splitlines(), text
assert "— 없음" not in text, text
# task-list failing costs the line its task name, not the gate: the lead stands in for what it unblocks.
saved_tasks = VIEWS.pop("task-list")
gates(GATE)
text = board.render(now=fleet.parse("2026-12-04T12:00:00Z"))["text"]
assert "- 게이트: Land PR #5: ACME-ENG-12? · lead-a · 7h 전부터 → lead-a" in text.splitlines(), text
VIEWS["task-list"] = saved_tasks
gates({**GATE, "status": "resolved", "resolution": "land", "resolved_at": "2026-12-04 11:00:00"})
text = board.render(now=fleet.parse("2026-12-04T12:00:00Z"))["text"]
assert "게이트" not in text and "🙋 **지금 오너가 할 일** — 없음" in text, text

# Every orchestration read went out with --full.
reads = [a for a in map(json.loads, LOG.read_text().splitlines()) if a[:1] == ["orchestration"] and a[1] != "send"]
assert reads and all("--full" in a for a in reads), [a for a in reads if "--full" not in a]
print("ok")
